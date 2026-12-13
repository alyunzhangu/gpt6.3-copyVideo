#!/usr/bin/env python3
"""Build static storyboard proof sheets from source samples and clean new stills."""
import argparse,math,os,subprocess,tempfile
from pathlib import Path
from workflow import binpath,read,safe,validate,valid_img

def ff(temp,*args):
    subprocess.run([binpath("ffmpeg"),"-nostdin","-loglevel","error","-y",*map(str,args)],
                   cwd=temp,check=True)

def sheets(job,root,mode,font):
    validate(job,root)
    dest=root/"review"
    dest.mkdir(exist_ok=True)
    styles={"compare":"左  原片    /    右  新版","new":"新版分镜","source":"原片取样"}
    english={"compare":"LEFT  ORIGINAL     /     RIGHT  REMAKE","new":"REMAKE","source":"SOURCE"}
    choices=[font,os.getenv("BOARD_FONT"),"/System/Library/Fonts/Hiragino Sans GB.ttc",
             "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc","C:/Windows/Fonts/msyh.ttc",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf","/System/Library/Fonts/Helvetica.ttc"]
    fontfile=next((Path(f).resolve() for f in choices if f and Path(f).is_file()),None)
    if fontfile is None:
        raise ValueError("请用 --font 指定一个能显示分镜标题的字体文件")
    plain=fontfile.name in ("DejaVuSans.ttf","Helvetica.ttc")
    beats=job['beats']
    compare=mode=='compare'
    w,h=(432,768) if compare else (540,960)
    bh=78
    cell=2*w+4 if compare else w
    scale=f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,format=yuv420p"
    keep=f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:0x141414,setsar=1,format=yuv420p"
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        try:(d/'font.ttc').symlink_to(fontfile)
        except OSError:
            import shutil
            shutil.copyfile(fontfile,d/'font.ttc')
        def text(key,body,x,y,sz,fg="white"):
            (d/f'{key}.txt').write_text(body,encoding='utf8')
            return f"drawtext=fontfile=font.ttc:textfile={key}.txt:expansion=none:fontsize={sz}:fontcolor={fg}:x={x}:y={y}"
        for off in range(0,len(beats),16):
            page=beats[off:off+16]
            cols=min(4,math.ceil(math.sqrt(len(page))))
            rows=math.ceil(len(page)/cols)
            stack=[];inputs=[]
            for k,b in enumerate(page):
                n=off+k+1
                args=[]
                if mode!='new':
                    sample=f'src{k}.png'
                    ff(d,'-ss',f"{b['sample']/30:.7f}",'-i',safe(root,job["source"]),'-frames:v','1',sample)
                    args+=['-i',sample]
                if mode!='source':
                    valid_img(root,b["image"])
                    args+=['-i',safe(root,b["image"])]
                filt=f'[0:v]{keep if mode=="source" else scale},'
                if compare:
                    filt=f'[0:v]{keep},pad=iw+4:ih:0:0:white[left];[1:v]{scale}[right];[left][right]hstack=inputs=2,'
                time=f"{b['start']/30:05.2f} – {b['end']/30:05.2f}s"
                action=b.get('action','').replace('\n',' ').strip()[:10 if compare else 6]
                title=f"{n:02d}" + (f"   {action}" if action and not plain else "")
                filt+=f"pad=iw:ih+{bh}:0:{bh}:0xE6EBE3,"
                filt+=text('name',title,16,'(78-th)/2',37 if compare else 29,'0x123D34')+','
                filt+=text('time',time,'w-tw-16','(78-th)/2',34 if compare else 26,'0x243F35')
                ff(d,*args,'-filter_complex',filt,'-frames:v','1',f'{k}.png')
                stack.append(f'{(cell+24)*(k%cols)}_{(h+bh+24)*(k//cols)}')
                inputs+=['-i',f'{k}.png']
            width=(cell+24)*cols+24
            height=(h+bh+24)*rows+118
            base=('xstack=inputs='+str(len(page))+':layout='+'|'.join(stack)+':fill=0xF8F6EE,') if len(page)>1 else ''
            base+=f'pad={width}:{height}:24:118:0xF8F6EE,drawbox=x=0:y=0:w=iw:h=94:color=0x123D34:t=fill,'
            base+=text('label',(english if plain else styles)[mode],24,'(94-th)/2',min(48,width//36))+','
            base+=text('secs',f"{job['frames']/30:.2f}s",'w-tw-24','(94-th)/2',min(42,width//28),'0xF5D69C')
            output=dest/f"{mode}-{1+off//16:02}.jpg"
            ff(d,*inputs,'-filter_complex',base,'-frames:v','1','-q:v','2',output)
            print(output)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',type=Path)
    p.add_argument('--mode',choices=['source','compare','new'],default='compare')
    p.add_argument('--font')
    args=p.parse_args()
    sheets(read(args.job),args.job.resolve().parent,args.mode,args.font)

