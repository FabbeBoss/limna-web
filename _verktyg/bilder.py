"""Skapar mindre varianter av sajtens foton, så att mobilen slipper ladda stora bilder.

Kör:  python3 _verktyg/bilder.py

- För varje .webp i img/ och dagbok/bilder/ som är bredare än 480 eller 800 px
  skapas namn-480.webp, namn-800.webp och namn-1200.webp (befintliga varianter skrivs inte om).
- Skriver dagbok/bilder/storlekar.js med bredd, höjd och varianter för
  dagboksbilderna. Dagboken och startsidan använder den för srcset, så nya
  dagboksbilder fungerar även om skriptet inte har körts (då utan srcset).
- Skapar små masker av logotypen (img/mask-ikon.png, img/mask-ord.png).
"""
import glob, json, os, re
from PIL import Image

ROT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BREDDER = (480, 800, 1200)
VARIANT = re.compile(r"-(\d+)\.webp$")


def varianter(fil):
    im = Image.open(fil)
    w, h = im.size
    gjorda = []
    for b in BREDDER:
        if w <= b + 40:
            continue
        ut = fil[:-5] + f"-{b}.webp"
        if not os.path.exists(ut):
            im.convert("RGB").resize((b, round(h * b / w)), Image.LANCZOS).save(ut, "WEBP", quality=74, method=6)
        gjorda.append(b)
    return w, h, gjorda


def main():
    for fil in sorted(glob.glob(os.path.join(ROT, "img", "*.webp"))):
        if not VARIANT.search(fil):
            varianter(fil)
    data = {}
    for fil in sorted(glob.glob(os.path.join(ROT, "dagbok", "bilder", "*.webp"))):
        if VARIANT.search(fil):
            continue
        w, h, v = varianter(fil)
        data["bilder/" + os.path.basename(fil)] = [w, h, v]
    with open(os.path.join(ROT, "dagbok", "bilder", "storlekar.js"), "w") as f:
        f.write("/* Genereras av _verktyg/bilder.py. Ändra inte för hand. [bredd, höjd, mindre varianter] */\n")
        rader = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in data.items())
        f.write("window.BILDSTORLEKAR = {\n" + rader + "\n};\n")
    for namn, hojd in (("ikon", 78), ("ord", 57)):
        src = Image.open(os.path.join(ROT, "img", f"limna-{namn}.png")).convert("RGBA")
        w, h = src.size
        src.resize((round(w * hojd / h), hojd), Image.LANCZOS).save(os.path.join(ROT, "img", f"mask-{namn}.png"), optimize=True)


if __name__ == "__main__":
    main()
