"""내레이션 mp3에 화면을 맞춰 최종 시연 영상을 만든다 (ffmpeg 필요).

사용법
  1) 장면별 녹음:  docs/video/audio/s01.mp3 ... sNN.mp3 를 넣고 (NN = scenes.json 장면 수, 지금 15)
        python docs/video/build_video.py
  2) 한 파일 녹음: python docs/video/build_video.py --single 녹음.mp3
        (장면 사이 2초 이상 쉰 구간을 찾아 장면 수만큼 자릅니다. 결과는 audio/ 에 저장되니 확인 후 다시 실행 가능)
  3) 소리 없는 미리보기: python docs/video/build_video.py --preview   (목표 길이로 무음 영상)
옵션: --subs  (narration.md 문장으로 자막 SRT 생성 + 영상에 입히기)
결과: docs/video/out/final.mp4 (1280x720, 30fps)
장면 추가: narration.md 에 '## s15 · 제목 (약 40초)' + scenes.json 에 같은 id 한 줄 (+ 화면이면 record_scenes.py 함수).
  미리보기 목표 길이는 narration.md 의 '(약 N초)' 를 우선 씁니다 (없으면 scenes.json 의 target_sec).
화면 맞추기 규칙
  - 슬라이드: 녹음 길이만큼 그대로 보여 줌
  - 화면 녹화가 녹음보다 짧으면 최대 0.8배까지 천천히 재생하고 남으면 마지막 화면에서 멈춰 기다림, 길면 최대 1.6배까지 빠르게 재생 후 남는 부분은 자름
"""
import argparse
import json
import re
import subprocess
from pathlib import Path

D = Path(__file__).resolve().parent
AUDIO, OUT, TMP = D / "audio", D / "out", D / "out" / "_parts"
PAD = 0.7  # 장면 끝 여유(초)


def sh(cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def dur(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def split_single(mp3, n):
    """무음 구간으로 한 파일을 n개 장면으로 나눈다."""
    r = subprocess.run(["ffmpeg", "-i", str(mp3), "-af", "silencedetect=noise=-35dB:d=1.2", "-f", "null", "-"],
                       capture_output=True, text=True)
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    pairs = re.findall(r"silence_end: ([\d.]+) \| silence_duration: ([\d.]+)", r.stderr)
    ends, durs = [float(e) for e, _ in pairs], [float(d) for _, d in pairs]
    sil = sorted(zip(starts, ends, durs), key=lambda x: -x[2])[: n - 1]
    if len(sil) < n - 1:
        raise SystemExit(f"쉬는 구간을 {len(sil)}개만 찾았습니다. 장면 사이를 2초 이상 쉬어 주세요 (필요: {n - 1}개).")
    cuts = sorted((s + e) / 2 for s, e, _ in sil)
    total = dur(mp3)
    bounds = [0.0] + cuts + [total]
    AUDIO.mkdir(exist_ok=True)
    for i in range(n):
        sh(["ffmpeg", "-y", "-i", str(mp3), "-ss", f"{bounds[i]:.2f}", "-to", f"{bounds[i + 1]:.2f}",
            "-af", "silenceremove=start_periods=1:start_threshold=-40dB,areverse,silenceremove=start_periods=1:start_threshold=-40dB,areverse",
            str(AUDIO / f"s{i + 1:02d}.mp3")])
    print("자른 파일:", ", ".join(f"s{i + 1:02d}={dur(AUDIO / f's{i + 1:02d}.mp3'):.1f}s" for i in range(n)))


def narration_sentences():
    t = (D.parent / "narration.md").read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r"## (s\d\d)[^\n]*\n(.*?)(?=\n## |\Z)", t, re.S):
        body = " ".join(m.group(2).split())
        out[m.group(1)] = [s.strip() for s in re.split(r"(?<=[.?!])\s+", body) if s.strip()]
    return out


def ts(x):
    h, r = divmod(x, 3600); m, s = divmod(r, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s - int(s)) * 1000):03d}"


def make_part(scene, length, out):
    src = D / scene["src"]
    vf_base = "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=white,fps=30,format=yuv420p"
    if scene["type"] == "slide":
        sh(["ffmpeg", "-y", "-loop", "1", "-i", str(src), "-t", f"{length:.2f}", "-vf", vf_base, "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(out)])
        return
    clip = dur(src)
    speed = 1.0
    if clip > length:
        speed = min(1.6, clip / length)
    elif clip < length:
        speed = max(0.8, clip / length)  # 녹음이 길면 최대 0.8배까지 천천히 재생해 멈춤 시간을 줄임
    eff = clip / speed
    hold = max(0.0, length - eff)
    vf = f"setpts=PTS/{speed:.4f},{vf_base},tpad=stop_mode=clone:stop_duration={hold:.2f}"
    sh(["ffmpeg", "-y", "-i", str(src), "-t", f"{length:.2f}", "-vf", vf, "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(out)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--single")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--subs", action="store_true")
    a = ap.parse_args()
    scenes = json.loads((D / "scenes.json").read_text(encoding="utf-8"))
    nar = (D.parent / "narration.md").read_text(encoding="utf-8")
    goal = {f"s{m.group(1)}": int(m.group(2)) for m in re.finditer(r"^## s(\d\d) · [^\n]*\(약 (\d+)초\)", nar, re.M)}
    ids = [sc["id"] for sc in scenes]
    if sorted(goal) != ids:
        raise SystemExit(f"narration.md 장면 {sorted(goal)} 와 scenes.json 장면 {ids} 이 다릅니다.")
    missing = [sc["src"] for sc in scenes if not (D / sc["src"]).exists()]
    if missing:
        raise SystemExit(f"화면 파일이 없습니다: {missing}")
    for sc in scenes:
        sc["target_sec"] = goal.get(sc["id"], sc["target_sec"])
    if a.single:
        split_single(Path(a.single), len(scenes))
    TMP.mkdir(parents=True, exist_ok=True)
    parts, srt, t0, sents = [], [], 0.0, narration_sentences()
    for sc in scenes:
        audio = AUDIO / f"{sc['id']}.mp3"
        if a.preview:
            alen = float(sc["target_sec"])
            sh(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", f"{alen + PAD:.2f}", "-c:a", "aac", str(TMP / f"{sc['id']}_a.m4a")])
        else:
            if not audio.exists():
                raise SystemExit(f"녹음 파일이 없습니다: {audio}")
            alen = dur(audio)
            sh(["ffmpeg", "-y", "-i", str(audio), "-af", f"apad=pad_dur={PAD}", "-t", f"{alen + PAD:.2f}",
                "-ar", "44100", "-ac", "2", "-c:a", "aac", "-b:a", "160k", str(TMP / f"{sc['id']}_a.m4a")])
        length = alen + PAD
        make_part(sc, length, TMP / f"{sc['id']}_v.mp4")
        sh(["ffmpeg", "-y", "-i", str(TMP / f"{sc['id']}_v.mp4"), "-i", str(TMP / f"{sc['id']}_a.m4a"),
            "-c:v", "copy", "-c:a", "copy", "-shortest", str(TMP / f"{sc['id']}.mp4")])
        parts.append(TMP / f"{sc['id']}.mp4")
        ss = sents.get(sc["id"], [])
        total_chars = sum(len(s) for s in ss) or 1
        cur = t0
        for s in ss:
            d = alen * len(s) / total_chars
            srt.append((cur, cur + d, s)); cur += d
        print(f"{sc['id']} {sc['title']}: {length:.1f}s")
        t0 += length
    lst = TMP / "list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
    OUT.mkdir(exist_ok=True)
    final = OUT / ("preview_no_voice.mp4" if a.preview else "final.mp4")
    sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(final)])
    (OUT / "subtitles.srt").write_text("".join(f"{i}\n{ts(s)} --> {ts(e)}\n{txt}\n\n" for i, (s, e, txt) in enumerate(srt, 1)), encoding="utf-8")
    if a.subs:
        subbed = final.with_name(final.stem + "_subs.mp4")
        sh(["ffmpeg", "-y", "-i", str(final), "-vf",
            f"subtitles={OUT / 'subtitles.srt'}:force_style='FontName=Noto Sans CJK KR,FontSize=20,Outline=2,MarginV=24'",
            "-c:a", "copy", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(subbed)])
        print("자막 입힌 영상:", subbed)
    print(f"완성: {final} ({t0 / 60:.1f}분)")


if __name__ == "__main__":
    main()
