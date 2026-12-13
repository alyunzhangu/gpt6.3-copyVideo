#!/usr/bin/env python3
"""Propose one-to-one mappings for generated scene changes in native frame numbers."""
import argparse
from pathlib import Path
import re
from workflow import read,save,run,validate
from finish import probe

def match(job,root,threshold):
    if not job.get("segments") or not 0<threshold<1:
        raise ValueError("需要完整分段计划和 0 到 1 之间的场景阈值")
    validate(job, root)
    mapped={}
    for s in job["segments"]:
        ident=str(s["id"])
        file=root/"clips"/f"s{ident}.mp4"
        count=int(probe(file)["video"]["nb_frames"])
        # Re-number actual input frames before selection. No fps filter here.
        vf=f"scale=180:-2,settb=1/30,setpts=N,select='gt(scene,{threshold})',metadata=print:file=-"
        info=run("ffmpeg","-nostdin","-protocol_whitelist","file","-i",file,"-an","-vf",vf,"-f","null","-")
        detected=[0]+[int(v) for v in re.findall(r"\bpts:\s*(\d+)\s+pts_time",info) if 0<int(v)<count]+[count]
        desired=[s['start']]+[b["start"] for b in job["beats"] if b.get("cut",True)
                              and s['start']<b['start']<s['end']]+[s['end']]
        print(f"s{ident} 原生切点 {detected}，目标帧 {desired}")
        if len(desired)!=len(detected):
            print("  数量不符，不做镜内重排，请对照原声检查该段")
            continue
        scale=(s['end']-s['start'])/count
        cuts=[[a,b,d-c] for a,b,c,d in zip(detected,detected[1:],desired,desired[1:])]
        if any(not .72<=(b-a)*scale/n<=1.35 for a,b,n in cuts):
            print("  时差过大，保留原节奏供复核")
            continue
        mapped[ident]=cuts
    return mapped

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("job",type=Path)
    p.add_argument("--threshold",type=float,default=.26)
    a=p.parse_args()
    root=a.job.resolve().parent
    output=root/"cuts.proposed.json"
    save(output,match(read(a.job),root,a.threshold))
    print(output)

