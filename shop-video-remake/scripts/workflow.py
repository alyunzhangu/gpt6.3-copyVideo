#!/usr/bin/env python3
"""Local intake, cut candidates and a frame-accurate job builder. No API calls."""
import argparse, json, math, os, re, shutil, subprocess, sys
from pathlib import Path

FPS = 30

def binpath(name):
    fallback = Path(os.environ.get("CODEX_HOME", Path.home()/".codex"))/"runtime/drama-commerce/bin"/name
    choice = os.getenv(name.upper()) or shutil.which(name) or (str(fallback) if fallback.is_file() else None)
    if not choice:
        raise ValueError(f"未找到 {name}，请安装 FFmpeg 或设置 {name.upper()}")
    return str(choice)

def run(name, *args):
    command = [binpath(name), "-v", "error", *map(str,args)]
    return subprocess.check_output(command, text=True)

def save(path, data):
    tmp = path.with_suffix(".pending")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    tmp.replace(path)

def probe(path):
    raw = json.loads(run("ffprobe","-show_streams","-show_format","-of","json",path))
    video = next((s for s in raw["streams"] if s["codec_type"]=="video" and not s.get("disposition",{}).get("attached_pic")),None)
    if not video:
        raise ValueError(f"缺少视频流 {path}")
    dur = float(video.get("duration") or raw["format"]["duration"])
    return dict(duration=dur, width=video["width"],height=video["height"],original_fps=video.get("avg_frame_rate"),
                audio=any(s["codec_type"]=="audio" for s in raw["streams"]))

def scan(path, threshold=.26):
    if not 0 < threshold < 1:
        raise ValueError("threshold 应介于 0 与 1")
    media=probe(path)
    frames=max(1,round(FPS*media["duration"]))
    filt=f"fps={FPS},scale=180:-2,select='gt(scene,{threshold})',metadata=print:file=-"
    detail=run("ffmpeg","-nostdin","-i",path,"-an","-vf",filt,"-f","null","-")
    cuts=sorted({int(n) for n in re.findall(r"\bpts:\s*(\d+)\s+pts_time",detail) if 0<int(n)<frames})
    return dict(**media,frames=frames,fps=FPS,cuts=cuts)

def read(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))

def safe(root, relative):
    if not isinstance(relative,str) or not relative.strip() or Path(relative).is_absolute():
        raise ValueError(f"需要项目内相对路径 {relative}")
    resolved=(root/relative).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"项目路径越界 {relative}")
    return resolved

def intervals(items, total, label):
    prev=0
    for i,row in enumerate(items,1):
        a,b=row.get("start"),row.get("end")
        if type(a)!=int or type(b)!=int or a!=prev or not a<b<=total:
            raise ValueError(f"{label} 第 {i} 项时间不连续或越界 {a}–{b}，期望从 {prev} 开始")
        prev=b
    if prev!=total:
        raise ValueError(f"{label} 未覆盖全片 {prev}/{total} 帧")

def valid_img(root, name):
    p=safe(root,name)
    if p.suffix.lower() not in {".png",".jpg",".jpeg",".webp"} or not p.is_file() or p.stat().st_size<16:
        raise ValueError(f"缺少有效图片 {name}")
    if not run("ffprobe","-select_streams","v:0","-show_entries","stream=width","-of","csv=p=0",p).strip():
        raise ValueError(f"无法读取图片 {name}")

def spoken(job,b):
    """Keep the source sentence unless the adaptation actually changes it."""
    if job.get("language")=="und" or b.get("omit_line"):
        return ""
    edited=(b.get("line") or "").strip()
    if edited:
        return edited
    lang=lambda code: re.split("[-_]",(code or "").lower())[0]
    original=lang(job.get("source_language"))
    target=lang(job.get("language"))
    if original and original not in ("auto",target):
        return ""
    return (b.get("source_line") or "").strip()

def check_adaptation(job,b):
    start=b["start"]
    if not isinstance(b.get("source_line"),str):
        raise ValueError(f"第 {start} 帧未核实原声，无对白请记录空字符串")
    if not all((b.get(k) or "").strip() for k in ("camera","motion")):
        raise ValueError(f"第 {start} 帧缺少机位或动作")
    source=b["source_line"].strip()
    target=spoken(job,b)
    if source and job.get("language")!="und":
        if not job.get("source_language") or job["source_language"]=="auto":
            raise ValueError("请从原片核实原声语言")
        if not target and not b.get("omit_line"):
            raise ValueError(f"第 {start} 帧缺少目标语言台词")
    if source!=target and job.get("language")!="und" and not (b.get("change_reason") or "").strip():
        raise ValueError(f"第 {start} 帧台词有变，请记录具体改动依据")

def validate(job,root,*,ready=False):
    total=job["frames"]
    if job.get("fps")!=FPS or not isinstance(total,int) or total<=0:
        raise ValueError("计划须为 30fps 成片时间线")
    intervals(job["beats"],total,"动作")
    current=job.get("remake_version")==2
    for b in job["beats"]:
        if type(b["sample"])!=int or not b["start"]<=b["sample"]<b["end"]:
            raise ValueError(f"代表帧必须落在动作区间 {b}")
        safe(root,b["image"])
        if ready:
            if current:check_adaptation(job,b)
            valid_img(root,b["image"])
    if not job.get("segments") and not ready:
        return
    intervals(job["segments"],total,"生成片段")
    for i,s in enumerate(job["segments"],1):
        if type(s["id"])!=int or s["id"]!=i or type(s["seconds"])!=int or not 4<=s["seconds"]<=45:
            raise ValueError(f"片段 {i} 编号或 4–45 秒整数时长错误")
        images=s["images"]
        if s["mode"] not in ("first_frame","reference") or not isinstance(images,list) or not 1<=len(images)<=50:
            raise ValueError(f"片段 {i} 缺少参考或模式无效")
        if s["mode"]=="first_frame" and len(images)!=1:
            raise ValueError(f"片段 {i} 首帧模式只接受一张图")
        first=next((b for b in job["beats"] if b["start"]==s["start"]),None)
        if i>1 and first and not first.get("cut",True) and not first.get("allow_split"):
            raise ValueError(f"片段 {i} 把连续动作拆成了两个生成任务，请保留同镜")
        for name in images:
            if not safe(root,name).is_relative_to((root.resolve()/"images")):
                raise ValueError("仅上传 images/ 下的干净生成图")
            if ready:
                valid_img(root,name)
        if ready:
            linked=[b for b in job["beats"] if s["start"]<=b["start"]<s["end"]]
            expected=list(dict.fromkeys(b["image"] for b in linked))
            if not linked or linked[0]["start"]!=s["start"] or linked[-1]["end"]!=s["end"]:
                raise ValueError(f"片段 {i} 切到了未拆开的动作")
            if any(b.get("standalone") for b in linked) and (len(linked)!=1 or s["mode"]!="first_frame"):
                raise ValueError(f"片段 {i} 须单独使用首帧模式")
            if images[:len(expected)]!=expected:
                raise ValueError(f"片段 {i} 图片缺失或顺序与动作不符")
        if ready and (not isinstance(s.get("prompt"),str) or not 0<len(s["prompt"].strip())<=20000):
            raise ValueError(f"片段 {i} 需要完整视频提示词")
        if ready and current and s["prompt"]!=compile_prompt(job,s):
            raise ValueError(f"片段 {i} 提示词与机位、动作或口播计划不一致，请修正分镜后重新编译")
        if any(int(k)<1 or int(k)>len(images) for k in re.findall(r"@图(\d+)",s.get('prompt',''))):
            raise ValueError(f"片段 {i} 提示词图号越界")
    if ready:
        plan_images={name for s in job["segments"] for name in s["images"]}
        if not all(b["image"] in plan_images for b in job["beats"]):
            raise ValueError("有分镜图未排入生成计划，请核对素材顺序")
        if job.get("issues"):
            raise ValueError("尚有未解决的商品、价格或原片冲突")
        if not job.get("language") or job["language"]=="auto" or not job.get("description","").strip():
            raise ValueError("生成前须明确语言和商品事实，可用 und 表示无口播")
        if job.get("mode")!="produce":
            raise ValueError("当前仅审图。用户明确要求生成后再将 mode 改为 produce")

def init(a):
    root=a.run.resolve()
    if root.exists() and any(root.iterdir()):
        raise ValueError("新任务需要空目录。已有任务请读取原 job.json 续做")
    src=a.video.expanduser().resolve(strict=True)
    images=[Path(v).expanduser().resolve(strict=True) for v in a.product+a.actor]
    for i in images:
        if not i.is_file() or not run("ffprobe","-select_streams","v:0","-show_entries","stream=width","-of","csv=p=0",i).strip():
            raise ValueError(f"无法读取 {i}")
    media=scan(src,a.threshold)
    root.mkdir(exist_ok=True,parents=True)
    for d in ("inputs","images","review","clips","qc","audio","final"):
        (root/d).mkdir(exist_ok=True)
    def copy(p,stem):
        filename=Path("inputs")/(stem+p.suffix.lower())
        shutil.copyfile(p,root/filename)
        return str(filename)
    refs=[copy(p,f"product-{i:02}") for i,p in enumerate(images[:len(a.product)],1)]
    refs+=[copy(p,f"actor-{i:02}") for i,p in enumerate(images[len(a.product):],1)]
    src=copy(src,"source")
    edges=[0,*media["cuts"],media["frames"]]
    beats=[dict(start=x,end=y,sample=(x+y)//2,cut=True,action="",camera="",motion="",
                source_line=None,line="",change_reason="",image=f"images/{i:02}.png")
           for i,(x,y) in enumerate(zip(edges,edges[1:]),1)]
    lang=a.language.strip() or a.source_language.strip() or "auto"
    job=dict(remake_version=2,source_language=a.source_language,relationship="",
             fps=FPS,frames=media["frames"],source=src,product=refs[:len(a.product)],actor=refs[len(a.product):],
             description=a.description,market=a.market,language=lang,subtitle_language=a.subtitles or lang,
             mode=a.mode,issues=[],beats=beats,segments=[])
    save(root/"source.json",media)
    save(root/"job.json",job)
    print(root/"job.json",f"{media['duration']:.3f}s",f"{len(beats)} 个候选镜头",f"音轨 {media['audio']}")

def groups(job):
    """Choose natural boundaries, preferring ~10s. Keep short adjacent cuts together."""
    total=job["frames"]
    single={(b["start"],b["end"]) for b in job["beats"] if b.get("standalone")}
    required={v for pair in single for v in pair}
    hard=sorted(({b["start"] for b in job["beats"] if b.get("cut",True)}|required|{total})-{0})
    opts={0:(0,[])}
    for end in hard:
        choices=[]
        for start,(score,parts) in opts.items():
            seconds=(end-start)/FPS
            if any(start<v<end for v in required):continue
            if seconds>45 or (seconds<3.5 and (start,end) not in single and not (start==0 and end==total)):
                continue
            cost=score+((seconds-10)/6)**2+0.25+max(0,seconds-15)
            choices.append((cost,parts+[end]))
        if choices:opts[end]=min(choices)
    if total not in opts:
        raise ValueError("连续画面超过单次时长，请按动作选衔接帧并用 --ends 手动分段")
    return opts[total][1]

def compile_prompt(job,s):
    # Preserve the author's exact dialogue. Never translate or infer prices here.
    beats=[b for b in job["beats"] if b["start"]<s["end"] and b["end"]>s["start"]]
    if any(not b.get("action","").strip() for b in beats):
        return ""
    single=s["mode"]=="first_frame"
    voice=job.get("voice","自然口语，语速与动作匹配，同一角色音色稳定").rstrip(".。")
    language=job.get("language","auto")
    market=job.get("market") or "沿用已确认场景"
    head=f"竖屏 9:16。目标市场 {market}。口播语言 {language}。{voice}。"
    if language=="und":head="竖屏 9:16。只录制指定环境声和动作声，没有对白或旁白。"
    lines=[head,job.get("continuity","保持参考中人物、服饰、包装、标签及产品比例，动作真实，光线自然。"),
           "按给定时间、人物关系、机位和动作顺序拍摄。只在标明硬切的位置切镜。保留反应、停顿和声音衔接，不另编剧情或示范。",
           "无新增字幕、贴纸、文字或水印，保留商品原标。逐字说指定台词，不改写、不加词、不重复，不念时间和动作指令。"]
    if job.get("relationship"):lines.append("角色关系："+job["relationship"])
    if s.get("direction"):lines.append(s["direction"])
    if single:lines.append("严格以首帧开始，本段一镜到底。")
    def sec(frame):
        return (max(s["start"],min(frame,s["end"]))-s["start"])*s["seconds"]/(s["end"]-s["start"])
    for n,b in enumerate(beats):
        ref="" if single else "@图"+str(1+s["images"].index(b["image"]))
        join="开场" if n==0 else ("硬切" if b.get("cut",True) else "同镜连续")
        move="。".join(str(x).strip(" 。") for x in (b.get("camera"),b.get("motion") or b["action"],b.get("sound")) if x)
        text=spoken(job,b)
        speech=(b.get("speaker") or "口播")+"“"+text+"”" if text else "无台词"
        lines.append(f'{sec(b["start"]):.2f}–{sec(b["end"]):.2f}秒 {join}{ref}。{move}。{speech}。')
    return "\n".join(lines)

def build(job,root,ends=None,seconds=None):
    validate({**job,"segments":[]},root)
    ends=ends or groups(job)
    if sorted(set(ends))!=ends or ends[-1]!=job["frames"] or ends[0]<=0:
        raise ValueError("分段终点须从小到大，末项为全片帧数")
    if not set(ends).issubset({b["end"] for b in job["beats"]}):
        raise ValueError("请先把跨段动作及其对白按衔接帧分成两行，避免重念")
    plan=[]
    start=0
    for i,end in enumerate(ends,1):
        beats=[b for b in job["beats"] if b["start"]<end and b["end"]>start]
        images=list(dict.fromkeys(b["image"] for b in beats))
        locked=len(images)==1 and not any(b.get("cut",True) for b in beats[1:]) and not beats[0].get("reference_mode")
        plan.append(dict(id=i,start=start,end=end,seconds=max(4,math.floor((end-start)/FPS+.5)),
                         images=images,mode="first_frame" if locked else "reference",prompt=""))
        start=end
    if seconds is not None:
        if len(seconds)!=len(plan):
            raise ValueError("每段都要有一个对应的生成秒数")
        for s,d in zip(plan,seconds):
            s["seconds"]=d
    for s in plan:s['prompt']=compile_prompt(job,s)
    job['segments']=plan
    validate(job,root)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("init")
    a.add_argument("run",type=Path)
    a.add_argument("--video",required=True,type=Path)
    a.add_argument("--product",required=True,action="append")
    a.add_argument("--actor",default=[],action="append")
    a.add_argument("--description",required=True)
    a.add_argument("--market",default="")
    a.add_argument("--language",default="")
    a.add_argument("--source-language",default="auto",help="Spoken language verified from the reference video")
    a.add_argument("--subtitles",default="")
    a.add_argument("--mode",choices=["review","produce"],default="produce")
    a.add_argument("--threshold",type=float,default=.26)
    a=sub.add_parser("scan")
    a.add_argument("input",type=Path)
    a.add_argument("--threshold",type=float,default=.26)
    a=sub.add_parser("plan")
    a.add_argument("job",type=Path)
    a.add_argument("--ends",help="Comma-separated output timeline endpoints including total, in frames")
    a.add_argument("--seconds",help="Optional comma-separated generated seconds per segment")
    a.add_argument("--replace",action="store_true")
    a=sub.add_parser("check")
    a.add_argument("job",type=Path)
    a.add_argument("--ready",action="store_true")
    a=sub.add_parser("compile",help="Refresh segment prompts without changing visual timing or image order")
    a.add_argument("job",type=Path)
    a=p.parse_args()
    if a.action=="init":return init(a)
    if a.action=="scan":return print(json.dumps(scan(a.input.resolve(),a.threshold),ensure_ascii=False))
    job=read(a.job)
    root=a.job.resolve().parent
    if a.action in ("plan","compile") and (root/"happywan/state.json").exists():
        raise ValueError("已有订单，请保留任务目录用于查回，改稿使用新目录")
    if a.action=="compile":
        if not job.get("segments"):raise ValueError("请先 plan 生成分段")
        for s in job["segments"]:s["prompt"]=compile_prompt(job,s)
        validate(job,root)
        save(a.job,job)
    elif a.action=="plan":
        if job.get("segments") and not a.replace: raise ValueError("已有分段，重新规划将清空提示词，确认后用 --replace")
        build(job,root,[int(x) for x in a.ends.split(",")] if a.ends else None,
              [int(x) for x in a.seconds.split(",")] if a.seconds else None)
        save(a.job,job)
    else:validate(job,root,ready=a.ready)
    print("OK",job["frames"],"frames",len(job["beats"]),"beats",len(job["segments"]),"segments",
          sum(s["seconds"] for s in job["segments"]),"generated seconds")

if __name__=="__main__":
    try:main()
    except (OSError,ValueError,KeyError,TypeError,subprocess.CalledProcessError) as e:sys.exit(str(e))
