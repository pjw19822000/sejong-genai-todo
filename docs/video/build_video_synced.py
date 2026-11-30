"""문장 단위 싱크 최종 영상: 장면 화면(1배속) + 본인 녹음(늘이거나 줄이지 않음) → docs/video/out/final.mp4

입력: scenes.json (장면 순서·화면), scenes/<장면>.json (record_scenes.py 가 남긴 문장 시작 표시),
      audio/sNN.mp3 (본인 녹음, 쉼 정리됨), sync/sentence_cuts.json (장면 녹음 안 문장 사이 쉼의 가운데 시각)
규칙: 표시가 있는 문장마다 한 구간. 화면이 더 길면 그 문장 뒤에만 무음, 목소리가 더 길면 구간 마지막 화면을 멈춤.
      배속·늘이기 없음. 슬라이드는 녹음 길이만큼 보여 줌. 장면 앞뒤 0.4초 여백. 자막 없음. -movflags +faststart.
사용: python docs/video/build_video_synced.py
"""
import json
import subprocess
from pathlib import Path

D = Path(__file__).resolve().parent
LEAD = TAIL = 0.4
VF = "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=white,fps=30,format=yuv420p"


def dur(p):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]))


def main():
    scenes = json.loads((D / "scenes.json").read_text(encoding="utf-8"))
    cuts = json.loads((D / "sync" / "sentence_cuts.json").read_text(encoding="utf-8"))
    work = D / "out" / "_parts_synced"
    work.mkdir(parents=True, exist_ok=True)
    parts, report, t = [], [], 0.0
    for sc in scenes:
        sid = sc["id"]
        au = D / "audio" / f"{sid}.mp3"
        alen = dur(au)
        out = work / f"{sid}.mp4"
        if sc["type"] == "slide":
            L = alen + LEAD + TAIL
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", str(D / sc["src"]), "-i", str(au),
                            "-filter_complex", f"[0:v]{VF},trim=duration={L:.3f}[v];[1:a]adelay={int(LEAD * 1000)}:all=1,apad=whole_dur={L:.3f},atrim=end={L:.3f},aresample=44100,aformat=channel_layouts=stereo[a]",
                            "-map", "[v]", "-map", "[a]", "-t", f"{L:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                            "-c:a", "aac", "-b:a", "160k", str(out)], check=True)
            segs = [{"k": 0, "v0": 0, "v1": alen, "a0": 0, "a1": alen, "len": alen, "silence_after": 0.0, "freeze": 0.0}]
        else:
            vid = D / sc["src"]
            vlen = dur(vid)
            marks = json.loads(vid.with_suffix(".json").read_text())["marks"]
            b = [0.0] + cuts[sid]["cuts"] + [alen]
            ks = [k for k, _ in marks]
            vs = [min(x, vlen) for _, x in marks] + [vlen]
            segs, fc, vl, al = [], [], [], []
            for i, k in enumerate(ks):
                k2 = ks[i + 1] if i + 1 < len(ks) else len(b) - 1
                a0, a1, v0, v1 = b[k], b[k2], vs[i], vs[i + 1]
                seg_len = max(v1 - v0, a1 - a0)
                segs.append({"k": k, "v0": v0, "v1": v1, "a0": a0, "a1": a1, "len": seg_len,
                             "silence_after": max(0.0, (v1 - v0) - (a1 - a0)), "freeze": max(0.0, (a1 - a0) - (v1 - v0))})
            n = len(segs)
            for i, s in enumerate(segs):
                lead = LEAD if i == 0 else 0.0
                tail = TAIL if i == n - 1 else 0.0
                L = s["len"] + lead + tail
                fz = L - lead - (s["v1"] - s["v0"])
                fc.append(f"[0:v]trim=start={s['v0']:.3f}:end={s['v1']:.3f},setpts=PTS-STARTPTS,"
                          f"tpad=start_mode=clone:start_duration={lead:.3f}:stop_mode=clone:stop_duration={fz:.3f}[v{i}]")
                fc.append(f"[1:a]atrim=start={s['a0']:.3f}:end={s['a1']:.3f},asetpts=PTS-STARTPTS,"
                          f"adelay={int(lead * 1000)}:all=1,apad=whole_dur={L:.3f},atrim=end={L:.3f}[a{i}]")
                vl.append(f"[v{i}]"); al.append(f"[a{i}]")
            fc.append("".join(vl) + f"concat=n={n}:v=1:a=0,{VF}[v]")
            fc.append("".join(al) + f"concat=n={n}:v=0:a=1,aresample=44100,aformat=channel_layouts=stereo[a]")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(vid), "-i", str(au), "-filter_complex", ";".join(fc),
                            "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                            "-c:a", "aac", "-b:a", "160k", str(out)], check=True)
        d = dur(out)
        sil = sum(s["silence_after"] for s in segs); fr = sum(s["freeze"] for s in segs)
        report.append({"scene": sid, "start": round(t, 2), "len": round(d, 2), "audio": round(alen, 2),
                       "silence_added": round(sil, 2), "freeze": round(fr, 2),
                       "segments": [{k: round(v, 2) if isinstance(v, float) else v for k, v in s.items()} for s in segs]})
        print(f"{sid} 시작 {t:6.1f}s 길이 {d:5.1f}s (녹음 {alen:.1f}s, 문장 뒤 무음 +{sil:.1f}s, 화면 멈춤 {fr:.1f}s)", flush=True)
        parts.append(out); t += d
    lst = work / "list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    final = D / "out" / "final.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy",
                    "-movflags", "+faststart", str(final)], check=True)
    (D / "sync" / "timing_final.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(f"완성: {final} ({dur(final):.1f}초)")


if __name__ == "__main__":
    main()
