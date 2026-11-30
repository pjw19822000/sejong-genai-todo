"""GitHub·시연 영상 주소를 docs/links.json 에 저장하고 QR 이미지를 만듭니다.

사용:
    python docs/set_links.py --github https://github.com/아이디/저장소 [--video https://youtu.be/영상]
그다음 python docs/build_portfolio.py 를 다시 실행하면 표지와 12장에 주소·QR 이 들어갑니다.
(주소를 안 준 항목은 기존 값을 그대로 둡니다)
"""
import argparse
import json
from pathlib import Path

import qrcode

D = Path(__file__).resolve().parent
LINKS = D / "links.json"

ap = argparse.ArgumentParser()
ap.add_argument("--github")
ap.add_argument("--video")
a = ap.parse_args()
links = json.loads(LINKS.read_text(encoding="utf-8")) if LINKS.exists() else {}
for name in ("github", "video"):
    url = getattr(a, name)
    if url:
        links[name] = url
        qrcode.make(url).save(D / "images" / f"qr_{name}.png")
        print(f"- {name}: {url} → docs/images/qr_{name}.png")
LINKS.write_text(json.dumps(links, ensure_ascii=False, indent=1), encoding="utf-8")
