"""Unit test for tools/prep_assets.py LIS parsing (no CODE V): python test/test_prep_assets.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import prep_assets as PA  # noqa: E402

# A made-up 4-element lens: L1, cemented L2+L3 (ED + flint), stop, moving L4 (moulded aspheric), cover glass.
LIS = """     INF
                RDY             THI     RMD       GLA           CCY   THC   GLC
> OBJ:        INFINITY        INFINITY                          100   100
    1:        40.00000        5.000000       HZF88_CDGM           0   100
    2:       200.00000        0.500000                            0   100
    3:        30.00000        6.000000       HFK61B_CDGM          0   100
    4:       -50.00000        1.200000       HZF52_CDGM           0   100
    5:        80.00000        3.000000                            0   100
  STO:        INFINITY        4.000000                          100   100
    7:        25.00000        3.000000       DZLAF85LN_CDGM       0   100
      ASP:
      K  :    0.000000   KC :     100
      A  :-.108358E-03   B  :-.140980E-06   C  :0.390874E-08   D  :-.673348E-10

    8:       -90.00000       20.000000                            0   100
      ASP:
      K  :    0.000000   KC :     100
      A  :-.871074E-04   B  :-.386316E-07   C  :0.299600E-08   D  :-.405822E-10

    9:        INFINITY        2.500000       BSC7_HOYA          100   100
   10:        INFINITY        1.000000                          100   100
  IMG:        INFINITY        0.000000                          100   100

SPECIFICATION DATA
   FNO        1.40000
   DIM             MM
   WL          656.30     587.60     546.10     486.10     435.80
   REF              3
   YRI        0.00000       5.00000      10.00000
             14.20000

REFRACTIVE INDICES
    GLASS CODE                     656.30       587.60       546.10       486.10       435.80
   HZF88_CDGM                    1.931211     1.945940     1.958268     1.983956     2.018512
   HFK61B_CDGM                   1.495138     1.496999     1.498453     1.501231     1.504507
   HZF52_CDGM                    1.836492     1.846653     1.855031     1.872104     1.894208
   DZLAF85LN_CDGM                1.839329     1.845576     1.850584     1.860427     1.872482
   BSC7_HOYA                     1.514318     1.516797     1.518718     1.522371     1.526673

ZOOM DATA

ZOOM TITLE
   POS  1 "INF"
   POS  2 "0.5M MFD"

                               POS 1       POS 2
   FNO                        1.40000     1.50000
   THI S0                    INFINITY   450.00000
   THC S0                         100         100
   THI S6                     4.00000     1.50000
   THC S6                         100           0
   THI S8                    20.00000    22.50000
   THC S8                         100           0

               POS 1      POS 2
INFINITE CONJUGATES
   EFL        50.0000    49.5000
   BFL         1.0000     0.5000
   FNO         1.4000     1.3900
AT USED CONJUGATES
   RED         0.0000     0.1000
   FNO         1.4000     1.5000
   OBJ DIS 0.1000E+15   450.0000
   OAL        46.2000    46.2000
   PARAXIAL IMAGE
    HT        14.0000    13.9000
    ANG        15.6000    15.0000
   ENTRANCE PUPIL
    DIA       35.7000    35.6000
Command End:
"""


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("ok  ", msg)


P = PA.parse_lis(LIS)
check(P["aperture"] == ("FNO", 1.4) and P["field_type"] == "YRI" and max(P["fields"]) == 14.2, "spec: FNO, YRI over two lines")
check(len(P["indices"]) == 5 and P["pos_titles"] == {1: "INF", 2: "0.5M MFD"}, "indices table and zoom titles")
F = PA.lens_facts(P)
check(F["elements"] == 4 and F["groups"] == 3 and F["cemented"] == [[2, 3]], "4 elements in 3 groups, L2+L3 cemented")
check(F["cover_glass"] == [{"glass": "BSC7", "thickness": 2.5}], "cover glass recognised and left out of the count")
check(F["ed_elements"] == [2] and F["high_index_elements"] == [1] and F["aspheric_elements"] == [4], "ED / high-index / aspheric elements")
e4 = F["element_table"][3]
check(e4["glass"] == "D-ZLAF85LN" and e4["aspheric_surfaces"] == [7, 8] and e4["moulding_glass_guess"], "CDGM name, aspheric surfaces counted with STO")
g = F["focus_groups"]
check([x["elements"] for x in g] == [[1, 3], [4, 4]] and g[1]["moving"] and g[1]["direction"] == "object" and g[1]["travel_mm"] == [0.0, -2.5],
      "focus group L4 found from the varying gaps, moves 2.5 mm toward the object")
p2 = F["positions"][1]
check(p2["object_distance_mm"] == 450.0 and abs(p2["object_to_image_mm"] - (450 + F["total_track_s1_to_image"])) < 0.05, "MFD measured from the image plane too")
check(abs(F["total_track_s1_to_image"] - 46.2) < 1e-6 and p2["efl"] == 49.5 and p2["working_fno"] == 1.5, "track and first-order data per position")
check(PA.short_id("MEIKE AF 58mm F1.2 MIX", set()) == "meike58f12", "short id")
tab = PA.parse_mtf_table("Frequency =>    30.000 cycle/mm\n   Field X Y\n       0.00000       0.959         0.959\n      14.20000       0.655         0.747\n")
check(PA.mtf_summary(tab, 14.2)["30"]["1.0"] == {"field_mm": 14.2, "S": 0.655, "T": 0.747}, "MTF table summary")
m = PA._photo_matcher({"name": "MEIKE AF 35mm F1.2 MIX", "brand": "MEIKE"})
check(m("meike35f12mix_leak_1.jpg") and m("Meike_AF_35mm_F1.2_MIX_front.png") and not m("Meike_AF_35mm_F1.7_Air.jpg")
      and not m("meike58f12mix_1.jpg"), "source photos matched by brand / focal / aperture, glued or not")
print("all prep_assets tests passed")
