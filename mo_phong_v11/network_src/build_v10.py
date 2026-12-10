"""Tao hcm_v10.net.xml tu hcm_v6.net.xml (qua plain XML):
  1. gop NX1 vao J28 (bo canh 0 m E4a/-E4a) - nut nay lam ket mo hinh lan phu (sublane)
  2. bo E25/-E25 (NTK 15/11: doan J10-J14 khong co ngoai thuc te)
  3. them canh bien de xe vao/ra dung huong that thay vi quay dau:
       J6 : Hai Ba Trung di tiep ve TB (vao + ra), Nguyen Thi Minh Khai di tiep ve DB (ra, 1 chieu)
       J1 : Hai Ba Trung di tiep ve DN qua Ly Tu Trong (vao + ra)
       K0 : Le Duan di tiep ve DB qua Mac Dinh Chi (vao + ra)
       J31: Nguyen Du tu phia DB vao (1 chieu ve TN)
  Cac nut khac giu nguyen ket noi va chuong trinh den cua v6.
"""
import math, re, subprocess, xml.etree.ElementTree as ET
nod = ET.parse("plain.nod.xml"); edg = ET.parse("plain.edg.xml"); con = ET.parse("plain.con.xml"); tll = ET.parse("plain.tll.xml")
N, E, C, T = nod.getroot(), edg.getroot(), con.getroot(), tll.getroot()
node = {n.get("id"): n for n in N.findall("node")}
edge = {e.get("id"): e for e in E.findall("edge")}
REGEN = {"J28", "NX1", "J10", "J14", "J6", "J1", "K0", "J31"}         # nut tao lai ket noi (+ den)

# --- 1. gop NX1 -> J28
for eid, attr in (("E4b", "from"), ("Enew", "from"), ("-E4b", "to"), ("-Enew", "to")):
    edge[eid].set(attr, "J28")
for eid in ("E4a", "-E4a", "E25", "-E25"):
    E.remove(edge.pop(eid))
N.remove(node.pop("NX1"))

# --- 3. canh bien
def stub(at, bearing, L=100.0):
    x, y = float(node[at].get("x")), float(node[at].get("y"))
    nid = f"{at}_b{int(bearing)}"
    if nid not in node:
        n = ET.SubElement(N, "node", id=nid, x=f"{x + L*math.sin(math.radians(bearing)):.2f}", y=f"{y + L*math.cos(math.radians(bearing)):.2f}", type="dead_end")
        node[nid] = n
    return nid
def add_edge(eid, a, b):
    edge[eid] = ET.SubElement(E, "edge", id=eid, attrib={"from": a, "to": b, "priority": "2", "numLanes": "2", "speed": "11.11", "width": "3.20"})
def bear(eid):
    a, b = node[edge[eid].get("from")], node[edge[eid].get("to")]
    return (math.degrees(math.atan2(float(b.get("x")) - float(a.get("x")), float(b.get("y")) - float(a.get("y")))) + 360) % 360
hbt_nw = bear("-E1"); ntmk_ne = bear("-E2"); hbt_se = bear("E16"); ld_ne = bear("-E0_1"); nd_ne = (bear("E17") + 180) % 360
s = stub("J6", hbt_nw);  add_edge("B_J6_HBT", "J6", s); add_edge("-B_J6_HBT", s, "J6")
s = stub("J6", ntmk_ne); add_edge("B_J6_NTMK", "J6", s)
s = stub("J1", hbt_se);  add_edge("B_J1_HBT", "J1", s); add_edge("-B_J1_HBT", s, "J1")
s = stub("K0", ld_ne);   add_edge("B_K0_LD", "K0", s); add_edge("-B_K0_LD", s, "K0")
s = stub("J31", nd_ne);  add_edge("-B_J31_ND", s, "J31")

# --- bo ket noi + den cua cac nut tao lai
to_node = {e.get("id"): e.get("to") for e in E.findall("edge")}
for c in list(C.findall("connection")):
    if to_node.get(c.get("from"), "NX1") in REGEN or c.get("from") in ("E4a", "-E4a", "E25", "-E25") or c.get("to") in ("E4a", "-E4a", "E25", "-E25"):
        C.remove(c)
for c in list(T.findall("connection")):
    if c.get("tl") in REGEN: T.remove(c)
for t in list(T.findall("tlLogic")):
    if t.get("id") in REGEN: T.remove(t)
for n in ("nod", "edg", "con", "tll"):
    {"nod": nod, "edg": edg, "con": con, "tll": tll}[n].write(f"v10.{n}.xml", encoding="UTF-8", xml_declaration=True)
cmd = ["netconvert", "-n", "v10.nod.xml", "-e", "v10.edg.xml", "-x", "v10.con.xml", "-i", "v10.tll.xml",
       "--offset.disable-normalization", "true", "--tls.default-type", "static", "--junctions.corner-detail", "5",
       "--junctions.limit-turn-speed", "5.5", "--output.street-names", "false", "--no-turnarounds", "true",
       "-o", "hcm_v10.net.xml"]
print(subprocess.run(cmd, capture_output=True, text=True).stdout[-800:])
