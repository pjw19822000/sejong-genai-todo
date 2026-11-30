"""녹음 4개 → 틀린 끝부분 제거 → 장면별 분할 → 1초 넘는 쉼을 1초로 → 음량 맞춤 → sNN.wav"""
import subprocess, json, numpy as np
SR=48000; R="/workspace/sejong/recordings/genai"
def load(p):
    b=subprocess.run(["ffmpeg","-v","error","-i",p,"-f","s16le","-ac","1","-ar",str(SR),"-"],capture_output=True,check=True).stdout
    return np.frombuffer(b,np.int16).astype(np.float32)/32768
A={i:load(f"{R}/rec{i}.m4a") for i in (1,2,3,4)}
# 틀린 끝부분 자르는 지점 (그 뒤는 다음 파일 앞에서 다시 녹음함)
KEEP_END={1:59.60, 2:127.28, 3:40.60, 4:len(A[4])/SR}
mid=lambda a,b:(a+b)/2
S={
 "s01":[(1,0,mid(18.74,21.88))],
 "s02":[(1,mid(18.74,21.88),mid(54.48,57.88))],
 "s03":[(1,mid(54.48,57.88),KEEP_END[1]),(2,0,mid(43.40,48.10))],
 "s04":[(2,mid(43.40,48.10),mid(69.02,73.90))],
 "s05":[(2,mid(69.02,73.90),mid(123.60,125.50))],
 "s06":[(2,mid(123.60,125.50),KEEP_END[2]),(3,0,KEEP_END[3])],
 "s07":[(4,0,mid(42.02,46.76))],
 "s08":[(4,mid(42.02,46.76),mid(88.98,92.76))],
 "s09":[(4,mid(88.98,92.76),mid(130.28,133.22))],
 "s10":[(4,mid(130.28,133.22),mid(174.76,179.18))],
 "s11":[(4,mid(174.76,179.18),mid(224.86,226.90))],
 "s12":[(4,mid(224.86,226.90),mid(243.98,247.90))],
 "s13":[(4,mid(243.98,247.90),mid(288.28,293.12))],
 "s14":[(4,mid(288.28,293.12),mid(331.88,333.76))],
 "s15":[(4,mid(331.88,333.76),KEEP_END[4])],
}
HOP=int(0.02*SR); TH=-42.0; MAXGAP=1.0; EDGE=0.15
def rms_db(x):
    n=len(x)//HOP; f=x[:n*HOP].reshape(n,HOP)
    return 20*np.log10(np.sqrt((f**2).mean(1))+1e-9)
def trim_edges(x):
    db=rms_db(x); v=np.where(db>TH)[0]
    if len(v)==0: return x
    a=max(0,v[0]*HOP-int(EDGE*SR)); b=min(len(x),(v[-1]+1)*HOP+int(EDGE*SR))
    return x[a:b]
def squeeze(x):
    """쉼(TH dB 이하)이 MAXGAP초보다 길면 가운데를 잘라 MAXGAP초로, 20ms 크로스페이드"""
    db=rms_db(x); sil=db<=TH
    # 숨소리 같은 짧은 잡음(0.12초 이하)이 끼어 있는 쉼도 하나의 쉼으로 본다
    k=0
    while k<len(sil):
        if not sil[k]:
            j=k
            while j<len(sil) and not sil[j]: j+=1
            if k>0 and j<len(sil) and (j-k)*HOP/SR<=0.12 and db[k:j].max()<-30: sil[k:j]=True
            k=j
        else: k+=1
    out=[]; pos=0; i=0; n=len(sil); removed=[]
    while i<n:
        if sil[i]:
            j=i
            while j<n and sil[j]: j+=1
            L=(j-i)*HOP/SR
            if L>MAXGAP:
                keep=int(MAXGAP*SR); a=i*HOP; b=j*HOP
                cut_a=a+keep//2; cut_b=b-keep//2
                out.append(x[pos:cut_a]); pos=cut_b; removed.append((a/SR,b/SR,L))
            i=j
        else: i+=1
    out.append(x[pos:])
    # 크로스페이드로 이어 붙이기
    fade=int(0.02*SR); y=out[0]
    for seg in out[1:]:
        if len(y)>fade and len(seg)>fade:
            w=np.linspace(0,1,fade); mixed=y[-fade:]*(1-w)+seg[:fade]*w
            y=np.concatenate([y[:-fade],mixed,seg[fade:]])
        else: y=np.concatenate([y,seg])
    return y,removed
info={}
for sid,parts in S.items():
    chunks=[]
    for f,t0,t1 in parts:
        chunks.append(trim_edges(A[f][int(t0*SR):int(t1*SR)]))
    gap=np.zeros(int(0.5*SR),np.float32)
    x=chunks[0]
    for c in chunks[1:]: x=np.concatenate([x,gap,c])
    raw=len(x)/SR
    y,rem=squeeze(x)
    info[sid]={"parts":parts,"raw":round(raw,2),"after":round(len(y)/SR,2),"pauses_shortened":len(rem)}
    pcm=(np.clip(y,-1,1)*32767).astype(np.int16).tobytes()
    subprocess.run(["ffmpeg","-y","-v","error","-f","s16le","-ar",str(SR),"-ac","1","-i","-",f"{R}/scenes/{sid}_raw.wav"],input=pcm,check=True)
json.dump(info,open(f"{R}/work/scenes_info.json","w"),indent=1)
for k,v in info.items(): print(k,v["raw"],"->",v["after"],"쉼",v["pauses_shortened"])
