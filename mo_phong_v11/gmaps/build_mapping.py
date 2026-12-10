#!/usr/bin/env python3
"""
Ghep 21 vung do mau Google Maps (traffic_segments.json cua TrafficAnalysis) voi edge SUMO cua hcm_v10.net.xml.

Cach lam
  1. Doi toa do: 6 dinh da giac trong anh_chuan.json co ca (lat, lon) va (x, y) pixel -> khop affine tu Web Mercator sang pixel
     (sai so 1,8-4,4 px, tuong duong hieu chuan cua tien ich ~4 px). Edge SUMO -> lon/lat (projParameter UTM 48) -> pixel.
  2. Mang SUMO lech duong that 10-35 m o vai doan (ve tay), nen KHONG doi trung khit. Danh sach edge cua tung con duong
     duoc chon tay theo ten nut (signal_map.json) va kiem bang anh; script chi tinh phan edge nam trong chieu dai vung
     (chieu len duong tam vung) va chia chieu.
  3. Vung duoc chia doi theo nua anh (vd "lan phia tren-trai"): Viet Nam di ben phai va Google ve vach mau cua moi chieu
     ben phai huong di, nen
        duong cheo len phai (huong DB-TN):  nua tren-trai = chieu di xuong-trai (TN),  nua duoi-phai = chieu di len-phai (DB)
        duong cheo xuong phai (huong DN-TB): nua tren-phai = chieu di len-trai (TB),   nua duoi-trai = chieu di xuong-phai (DN)
     Neu duong chi co 1 chieu trong SUMO thi ca hai nua cung ghep vao chieu do (so sanh nhu trung binh hai nua).
Ket qua: gmaps/segments_sumo.json va gmaps/kiem_tra_ghep_doan.png
"""
import json, os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import sumolib

STREETS = {   # vung -> (ten duong, cac edge SUMO cua doan duong do, ca hai chieu neu co)
    "Nam Kỳ Khởi Nghĩa": ("Nam Kỳ Khởi Nghĩa", ["-E14a", "-E36", "-E39", "E42"]),
    "Nguyễn Thị Minh Khai - làn phía trên-trái ảnh": ("Nguyễn Thị Minh Khai", ["E14b", "E5", "-E2"]),
    "Nguyễn Thị Minh Khai - làn phía dưới-phải ảnh": ("Nguyễn Thị Minh Khai", ["E14b", "E5", "-E2"]),
    "Alexandre - làn phía trên-trái ảnh": ("Alexandre de Rhodes", ["E11", "-E11", "E21", "-E21", "E32", "-E32"]),
    "Alexandre - làn phía dưới-phải ảnh": ("Alexandre de Rhodes", ["E11", "-E11", "E21", "-E21", "E32", "-E32"]),
    "Lê Duẩn 1 - làn phía trên-trái ảnh": ("Lê Duẩn (J21-J8)", ["E19", "-E19", "E28", "-E28"]),
    "Lê Duẩn 1 - làn phía dưới-phải ảnh": ("Lê Duẩn (J21-J8)", ["E19", "-E19", "E28", "-E28"]),
    "Lê Duẩn 2 - làn phía trên-trái ảnh": ("Lê Duẩn (J29-K0)", ["E7", "-E7", "E0_1", "-E0_1"]),
    "Lê Duẩn 2 - làn phía dưới-phải ảnh": ("Lê Duẩn (J29-K0)", ["E7", "-E7", "E0_1", "-E0_1"]),
    "Hàn Thuyên": ("Hàn Thuyên", ["E26", "-E26", "E38", "-E38"]),
    "Nguyễn Du": ("Nguyễn Du", ["E17", "E27", "-E31", "E35", "-E40"]),
    "Lý Tự Trọng": ("Lý Tự Trọng", []),                       # khong co trong mang SUMO
    "Hai Bà Trưng - làn phía trên-phải ảnh": ("Hai Bà Trưng", ["E1", "-E1", "E3", "-E3", "E8", "-E8", "E9", "-E9", "E16", "-E16"]),
    "Hai Bà Trưng - làn phía dưới-trái ảnh": ("Hai Bà Trưng", ["E1", "-E1", "E3", "-E3", "E8", "-E8", "E9", "-E9", "E16", "-E16"]),
    "Phạm Ngọc Thạch": ("Phạm Ngọc Thạch", ["E6", "-E6"]),
    "Platauer": ("Pasteur", ["E15", "E22", "E29", "-E37", "E41"]),
    "Phạm Ngọc Thạch 2": ("đoạn J15–J3 (tên theo vùng gốc)", ["E33", "-E33"]),
    "Paris 1": ("Công xã Paris (J8-J18)", ["E20", "-E23", "-E30"]),
    "Paris 2": ("Công xã Paris (J29-J12)", ["E24", "-E18", "-E13"]),
    "Nguyễn Văn Chiêm - làn phía trên ảnh": ("Nguyễn Văn Chiêm", ["E4b", "-E4b"]),
    "Nguyễn Văn Chiêm - làn phía dưới ảnh": ("Nguyễn Văn Chiêm", ["E4b", "-E4b"]),
}
HALF = {"trên-trái": "upper-left", "dưới-phải": "lower-right", "trên-phải": "upper-right", "dưới-trái": "lower-left",
        "phía trên ảnh": "upper-left", "phía dưới ảnh": "lower-right"}
MIN_OVERLAP_M = 15.0


FRAME = HERE          # thu muc khung anh: anh_chuan.json/png + traffic_segments.json (vd gmaps/khung_17z)


def load():
    J = json.load(open(os.path.join(FRAME, "anh_chuan.json"), encoding="utf-8"))
    seg = json.load(open(os.path.join(FRAME, "traffic_segments.json"), encoding="utf-8"))["regions"]
    net = sumolib.net.readNet(os.path.join(ROOT, "hcm_v10.net.xml"))
    ll = np.array(J["polygon"])
    px = np.array(J.get("polygonCropPixelsImageMatched") or J["polygonCropPixels"])   # khung 17z: dinh tinh bang so khop anh
    merc = lambda lat, lon: np.c_[np.radians(lon), np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))]
    X = np.c_[merc(ll[:, 0], ll[:, 1]), np.ones(len(ll))]
    coef, *_ = np.linalg.lstsq(X, px, rcond=None)
    resid = np.sqrt(((X @ coef - px) ** 2).sum(1))

    def xy2px(x, y):
        lon, lat = net.convertXY2LonLat(x, y)
        return (np.c_[merc(np.array([lat]), np.array([lon])), [1.0]] @ coef)[0]
    return J, seg, net, xy2px, resid


def centerline(p):
    p = np.array(p); L = [np.linalg.norm(p[(k + 1) % 4] - p[k]) for k in range(4)]; k = int(np.argmin(L))
    return (p[k] + p[(k + 1) % 4]) / 2, (p[(k + 2) % 4] + p[(k + 3) % 4]) / 2


def heading(d):
    """huong tren anh (y huong xuong): NE, SW, SE, NW"""
    return ("N" if d[1] < 0 else "S") + ("E" if d[0] > 0 else "W")


def side_dir(name):
    """chieu xe ung voi nua vung (luat di ben phai) hoac None neu vung khong chia nua"""
    for k, h in HALF.items():
        if k in name:
            return {"upper-left": "SW", "lower-right": "NE", "upper-right": "NW", "lower-left": "SE"}[h]
    return None


def build(out_path=None):
    J, seg, net, xy2px, resid = load()
    out = {}
    for name, poly in seg.items():
        street, eids = STREETS[name]
        A, B = centerline(poly); u = (B - A) / np.linalg.norm(B - A); Lr = np.linalg.norm(B - A)
        want = side_dir(name)
        dirs = {heading(xy2px(*net.getEdge(e).getShape()[-1]) - xy2px(*net.getEdge(e).getShape()[0])) for e in eids}
        two_way = len(dirs) > 1
        edges = {}
        for e in eids:
            E = net.getEdge(e); sh = E.getShape()
            P = np.array([xy2px(x, y) for x, y in sh]); hd = heading(P[-1] - P[0])
            if want and two_way and hd != want:
                continue
            # vi tri doc edge (m) cua cac diem hinh dang, va tham so chieu len duong tam vung
            cum = np.r_[0, np.cumsum(np.linalg.norm(np.diff(np.array(sh), axis=0), axis=1))]
            cum = cum / max(cum[-1], 1e-9) * E.getLength()
            s = (P - A) @ u
            fine = np.linspace(0, 1, 101); pos = np.interp(fine, np.linspace(0, 1, len(cum)), cum)
            sf = np.interp(fine, np.linspace(0, 1, len(s)), s)
            inside = (sf >= 0) & (sf <= Lr)
            if not inside.any():
                continue
            lo, hi = float(pos[inside].min()), float(pos[inside].max())
            if hi - lo < MIN_OVERLAP_M:
                continue
            edges[e] = [round(lo, 1), round(hi, 1)]
        out[name] = dict(street=street, direction=("none" if not eids else (want if (want and two_way) else ("both" if two_way else "one-way"))),
                         edges=edges, length_m=round(sum(h - l for l, h in edges.values()), 1),
                         note=("khong co duong nay trong mang SUMO" if not eids else ""))
    meta = dict(source="TrafficDensityAnalysis/TrafficAnalysis/traffic_segments.json", reference_image="anh_chuan.png",
                pixel_fit_residual_px=[round(float(r), 2) for r in resid],
                rule="nua vung -> chieu xe theo luat di ben phai; duong 1 chieu trong SUMO: ca hai nua ghep vao chieu do")
    meta["frame"] = os.path.relpath(FRAME, HERE)
    json.dump(dict(meta=meta, segments=out), open(out_path or os.path.join(HERE, "segments_sumo.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    draw(seg, net, xy2px, out)
    return out


def draw(seg, net, xy2px, out):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.open(os.path.join(FRAME, "anh_chuan.png")).convert("RGBA")
    bg = Image.new("RGBA", im.size, "white"); bg.alpha_composite(im)
    S = 2; big = bg.resize((im.width * S, im.height * S)); dr = ImageDraw.Draw(big, "RGBA")
    ft = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
    fs = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)
    pal = [(31, 119, 180), (255, 127, 14), (44, 160, 44), (214, 39, 40), (148, 103, 189), (140, 86, 75), (227, 119, 194),
           (23, 190, 207), (188, 189, 34), (127, 127, 127)]
    for e in net.getEdges():                       # mang SUMO mo nhat
        if e.getFunction() == "internal": continue
        dr.line([tuple(xy2px(x, y) * S) for x, y in e.getShape()], fill=(90, 90, 90, 90), width=1)
    for i, (name, poly) in enumerate(seg.items()):
        c = pal[i % len(pal)]
        dr.polygon([(x * S, y * S) for x, y in poly], outline=c + (255,), fill=c + (45,))
        for e, (lo, hi) in out[name]["edges"].items():
            E = net.getEdge(e); L = E.getLength(); sh = np.array(E.getShape())
            cum = np.r_[0, np.cumsum(np.linalg.norm(np.diff(sh, axis=0), axis=1))]; cum = cum / cum[-1] * L
            ts = np.linspace(lo, hi, 20)
            pts = [tuple(xy2px(np.interp(t, cum, sh[:, 0]), np.interp(t, cum, sh[:, 1])) * S) for t in ts]
            dr.line(pts, fill=c + (255,), width=5)
            dr.polygon([pts[-1], tuple(np.array(pts[-1]) - 0)], outline=c + (255,))
            a, b = np.array(pts[-3]), np.array(pts[-1]); d = (b - a) / (np.linalg.norm(b - a) + 1e-9); n = np.array([-d[1], d[0]])
            dr.polygon([tuple(b + d * 10), tuple(b - d * 6 + n * 8), tuple(b - d * 6 - n * 8)], fill=c + (255,))
            m = np.array(pts[10]); dr.text(tuple(m + n * 10), e, fill=(0, 0, 0, 255), font=fs)
        cc = np.array(poly).mean(0) * S
        dr.rectangle([cc[0] - 16, cc[1] - 14, cc[0] + 18, cc[1] + 14], fill=(255, 255, 255, 230), outline=c + (255,), width=2)
        dr.text((cc[0] - 12, cc[1] - 13), str(i), fill=(0, 0, 0, 255), font=ft)
    big.save(os.path.join(FRAME, "kiem_tra_ghep_doan.png"))


if __name__ == "__main__":
    # python gmaps/build_mapping.py                 -> khung goc (zoom 17.25), ghi gmaps/segments_sumo.json
    # python gmaps/build_mapping.py --frame khung_17z [--out file]  -> dung khung khac (ket qua ghep phai giong nhau)
    if "--frame" in sys.argv:
        FRAME = os.path.join(HERE, sys.argv[sys.argv.index("--frame") + 1])
    out = build(sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None)
    for i, (n, s) in enumerate(out.items()):
        print(f"{i:2d} {n[:44]:44s} {s['direction']:8s} {s['length_m']:6.0f} m  {', '.join(f'{e}[{l:.0f}-{h:.0f}]' for e, (l, h) in s['edges'].items())}")
