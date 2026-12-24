"""The demo story. Every company, project and event here is invented.

Only the ports and cities are real. Times are expressed relative to the day the
database is built, so the demo is always about the present.
"""

PROJECTS = [
    # code, name, country, city, lat, lon, delay cost per day (USD)
    ("MVP", "Maasvlakte Peaker Plant", "Netherlands", "Rotterdam", 51.95, 4.03, 42_000),
    ("BDC", "Baltic East Data Centre", "Poland", "Gdansk", 54.35, 18.65, 65_000),
    ("CHD", "Colombo Harbour Desalination", "Sri Lanka", "Colombo", 6.95, 79.85, 28_000),
    ("PGH", "Pilbara Green Hydrogen Hub", "Australia", "Port Hedland", -20.31, 118.58, 80_000),
    ("KRS", "Kestrel Ridge Substation", "United Kingdom", "Aberdeen", 57.15, -2.09, 35_000),
]

SUPPLIERS = [
    # code, name, country, city, lat, lon, late rate, typical days late
    ("HAL", "Halden Transformatoren", "Germany", "Nuremberg", 49.45, 11.08, 0.34, 16),
    ("MER", "Meridian Schaltanlagen", "Germany", "Leipzig", 51.34, 12.37, 0.16, 9),
    ("KUR", "Kurose Turbomachinery", "Japan", "Kobe", 34.69, 135.20, 0.05, 5),
    ("TLH", "Tianlong Heavy Electric", "China", "Shanghai", 31.23, 121.47, 0.30, 14),
    ("COB", "Cobalt Flow Systems", "United States", "Houston", 29.76, -95.37, 0.13, 8),
    ("VST", "Vesta Thermica", "Italy", "Genoa", 44.41, 8.93, 0.21, 11),
    ("HNP", "Haneul Power Equipment", "South Korea", "Changwon", 35.23, 128.68, 0.07, 6),
    ("DCP", "Deccan Pumpworks", "India", "Chennai", 13.08, 80.27, 0.24, 12),
]

PORTS = [
    ("DEHAM", "Hamburg", "Germany", 53.54, 9.98),
    ("NLRTM", "Rotterdam", "Netherlands", 51.95, 4.14),
    ("PLGDN", "Gdansk", "Poland", 54.40, 18.67),
    ("LKCMB", "Colombo", "Sri Lanka", 6.95, 79.84),
    ("AUPHE", "Port Hedland", "Australia", -20.31, 118.57),
    ("GBABD", "Aberdeen", "United Kingdom", 57.14, -2.08),
    ("CNSHA", "Shanghai", "China", 31.36, 121.61),
    ("JPUKB", "Kobe", "Japan", 34.67, 135.21),
    ("USHOU", "Houston", "United States", 29.73, -95.27),
    ("ITGOA", "Genoa", "Italy", 44.40, 8.92),
    ("KRPUS", "Busan", "South Korea", 35.10, 129.04),
    ("INMAA", "Chennai", "India", 13.10, 80.29),
]

# Durations in days: engineering, manufacturing, testing, dispatch, transit, delivery.
# `need_in` is days from today to the need date, `float` the planned buffer
# before it. `slips` are (weeks ago, first milestone affected, days) and are the
# supplier's own forecast changes.
SHIPMENTS = [
    dict(id="KL-1001", project="CHD", supplier="HAL", mode="ocean", route=("DEHAM", "LKCMB"),
         equipment="33/6.6 kV power transformer, 20 MVA", category="Transformer",
         incoterm="CIP", value=1_180_000, weight=41_000, lines=3, need_in=58, float=9,
         durations=(40, 170, 14, 9, 32, 5), slips=[(5, 2, 7), (2, 2, 9)]),
    dict(id="KL-1002", project="PGH", supplier="HAL", mode="ocean", route=("DEHAM", "AUPHE"),
         equipment="132 kV rectifier transformer", category="Transformer",
         incoterm="FCA", value=2_450_000, weight=88_000, lines=4, need_in=96, float=14,
         durations=(45, 210, 16, 10, 44, 6), slips=[(4, 2, 12), (1, 2, 11)]),
    dict(id="KL-1003", project="KRS", supplier="MER", mode="ocean", route=("DEHAM", "GBABD"),
         equipment="400 kV gas-insulated switchgear bay", category="Switchgear",
         incoterm="DAP", value=1_640_000, weight=23_500, lines=6, need_in=41, float=10,
         durations=(35, 150, 15, 8, 6, 5), slips=[(3, 4, 4)]),
    dict(id="KL-1004", project="BDC", supplier="MER", mode="road", route=("DEHAM", "PLGDN"),
         equipment="Medium-voltage switchgear, 24 panels", category="Switchgear",
         incoterm="DAP", value=890_000, weight=17_200, lines=5, need_in=74, float=16,
         durations=(30, 120, 10, 6, 4, 4), slips=[]),
    dict(id="KL-1005", project="MVP", supplier="KUR", mode="ocean", route=("JPUKB", "NLRTM"),
         equipment="Aeroderivative gas turbine, 48 MW", category="Turbine",
         incoterm="CIF", value=14_800_000, weight=112_000, lines=2, need_in=132, float=15,
         durations=(60, 260, 25, 12, 41, 8), slips=[]),
    dict(id="KL-1006", project="MVP", supplier="TLH", mode="ocean", route=("CNSHA", "NLRTM"),
         equipment="Generator step-up transformer, 60 MVA", category="Transformer",
         incoterm="CIF", value=2_050_000, weight=96_000, lines=3, need_in=88, float=6,
         durations=(40, 190, 15, 10, 39, 6), slips=[(6, 2, 8), (3, 2, 6)]),
    dict(id="KL-1007", project="PGH", supplier="TLH", mode="ocean", route=("CNSHA", "AUPHE"),
         equipment="Alkaline electrolyser stacks, set of 8", category="Electrolyser",
         incoterm="FOB", value=6_300_000, weight=54_000, lines=8, need_in=112, float=12,
         durations=(50, 200, 20, 9, 19, 6), slips=[(2, 2, 9)]),
    dict(id="KL-1008", project="CHD", supplier="DCP", mode="ocean", route=("INMAA", "LKCMB"),
         equipment="High-pressure RO feed pumps, set of 6", category="Pump",
         incoterm="CIF", value=1_320_000, weight=19_800, lines=6, need_in=49, float=12,
         durations=(25, 110, 12, 6, 5, 4), slips=[(1, 3, 5)]),
    dict(id="KL-1009", project="CHD", supplier="VST", mode="ocean", route=("ITGOA", "LKCMB"),
         equipment="Energy recovery heat exchangers", category="Heat exchanger",
         incoterm="CIP", value=760_000, weight=28_400, lines=4, need_in=83, float=18,
         durations=(30, 125, 10, 7, 24, 5), slips=[]),
    dict(id="KL-1010", project="BDC", supplier="COB", mode="air", route=("USHOU", "PLGDN"),
         equipment="Precision cooling units, set of 12", category="Cooling",
         incoterm="DDP", value=1_950_000, weight=14_600, lines=12, need_in=36, float=8,
         durations=(20, 95, 9, 5, 4, 4), slips=[]),
    dict(id="KL-1011", project="PGH", supplier="HNP", mode="ocean", route=("KRPUS", "AUPHE"),
         equipment="Hydrogen compressor train", category="Compressor",
         incoterm="CIF", value=8_900_000, weight=73_000, lines=5, need_in=150, float=20,
         durations=(55, 240, 22, 10, 17, 7), slips=[]),
    dict(id="KL-1012", project="KRS", supplier="HNP", mode="ocean", route=("KRPUS", "GBABD"),
         equipment="STATCOM converter module", category="Power electronics",
         incoterm="CIF", value=5_400_000, weight=37_500, lines=3, need_in=121, float=17,
         durations=(45, 180, 18, 9, 43, 5), slips=[(4, 2, 5)]),
    dict(id="KL-1013", project="MVP", supplier="VST", mode="road", route=("ITGOA", "NLRTM"),
         equipment="Lube oil cooling skid", category="Cooling",
         incoterm="DAP", value=410_000, weight=9_700, lines=3, need_in=29, float=9,
         durations=(20, 85, 8, 4, 4, 3), slips=[]),
    dict(id="KL-1014", project="BDC", supplier="KUR", mode="ocean", route=("JPUKB", "PLGDN"),
         equipment="Standby diesel generators, 4 x 3 MW", category="Generator",
         incoterm="CIF", value=4_700_000, weight=128_000, lines=4, need_in=103, float=15,
         durations=(35, 160, 16, 8, 45, 5), slips=[]),
]

# What the web agents concluded in each weekly pass, oldest first. Keys are
# weeks ago. The forecaster's own schedule findings are computed, not scripted.
JUDGMENTS = {
    7: [
        dict(shipment="KL-1001", domain="logistics", severity=18, confidence=82, material=0,
             verdict="Hamburg terminals are working normally ahead of this sailing.",
             evidence="No labour or congestion notices for Hamburg this week."),
        dict(shipment="KL-1006", domain="tariff", severity=32, confidence=58, material=0,
             verdict="The EU has opened a consultation on duties for large power transformers. "
                     "Nothing is in force.",
             evidence="Consultation notice lists transformers above 10 MVA."),
    ],
    6: [
        dict(shipment="KL-1012", domain="political", severity=38, confidence=52, material=0,
             verdict="Commentary about Korean export licensing for converter modules. No "
                     "measure has been drafted.",
             evidence="Two opinion pieces, no official text."),
    ],
    5: [
        dict(shipment="KL-1001", domain="logistics", severity=44, confidence=66, material=0,
             verdict="A one-day warning strike left Hamburg with a berth backlog of about three "
                     "days. The current buffer absorbs it.",
             evidence="Terminal operators report a three-day berth backlog."),
        dict(shipment="KL-1003", domain="logistics", severity=42, confidence=64, material=0,
             verdict="Same Hamburg backlog. The short sea leg to Aberdeen has room for it.",
             evidence="Feeder services out of Hamburg are running two to three days late."),
    ],
    4: [
        dict(shipment="KL-1006", domain="tariff", severity=48, confidence=60, material=0,
             verdict="A draft puts an 8% provisional duty on transformers from China. This is "
                     "cost exposure rather than a threat to the date.",
             evidence="Draft regulation proposes an 8% provisional duty."),
        dict(shipment="KL-1007", domain="logistics", severity=36, confidence=71, material=0,
             verdict="Two typhoon closures at Shanghai this month, each under 36 hours.",
             evidence="Port closed twice, for 22 and 34 hours."),
    ],
    3: [
        dict(shipment="KL-1001", domain="logistics", severity=68, confidence=70, material=1,
             verdict="Dockworkers called an open-ended strike at the Port of Hamburg. The booked "
                     "slot will be lost and the buffer no longer covers the wait.",
             why="the expected queue is longer than the remaining buffer.",
             evidence="The union announced an open-ended strike at all Hamburg terminals."),
        dict(shipment="KL-1002", domain="logistics", severity=55, confidence=66, material=0,
             verdict="Same Hamburg strike, but this unit does not ship for several weeks.",
             evidence="Carriers are quoting eight to ten days to clear the queue."),
        dict(shipment="KL-1003", domain="logistics", severity=64, confidence=69, material=1,
             verdict="Same Hamburg strike. Feeder sailings to Aberdeen are suspended.",
             why="there is no feeder service to carry it.",
             evidence="Two feeder operators suspended Hamburg calls."),
    ],
    2: [
        dict(shipment="KL-1006", domain="tariff", severity=61, confidence=57, material=0,
             verdict="The provisional duty goes to a vote this month. If it passes before "
                     "customs clearance it adds about USD 164,000.",
             evidence="Committee vote scheduled; 8% of a USD 2.05 million order."),
        dict(shipment="KL-1012", domain="political", severity=36, confidence=54, material=0,
             verdict="More commentary on Korean export licensing. Still no measure.",
             evidence="One further opinion piece."),
        dict(shipment="KL-1007", domain="logistics", severity=47, confidence=65, material=0,
             verdict="Shanghai is working through a yard backlog after the closures.",
             evidence="Average yard dwell time up from three to five days."),
    ],
    1: [
        dict(shipment="KL-1001", domain="logistics", severity=74, confidence=72, material=1,
             verdict="The Hamburg strike is in its third week with talks suspended. Expect ten "
                     "or more days of delay for cargo without a new booking.",
             why="the strike now outlasts any buffer this shipment has.",
             evidence="Talks were suspended without a new date."),
        dict(shipment="KL-1002", domain="logistics", severity=60, confidence=68, material=1,
             verdict="If the strike runs another month it reaches this shipment's sailing window.",
             why="its dispatch now falls inside the likely queue.",
             evidence="Carriers now quote twelve days to clear the queue."),
        dict(shipment="KL-1003", domain="logistics", severity=66, confidence=71, material=1,
             verdict="Feeder sailings to Aberdeen remain suspended. A Bremerhaven slot is "
                     "available but not booked.",
             why="no carrier is confirmed for the sea leg.",
             evidence="Bremerhaven feeder has space on the next two sailings."),
    ],
    0: [
        dict(shipment="KL-1006", domain="tariff", severity=63, confidence=59, material=1,
             verdict="The committee approved the 8% provisional duty. It applies from the first "
                     "of next month, before this unit clears customs.",
             why="clearance will need a duty deposit that is not in the budget.",
             evidence="Committee approved the provisional duty."),
        dict(shipment="KL-1007", domain="logistics", severity=52, confidence=63, material=0,
             verdict="The Shanghai yard backlog is easing slowly. A one-week wait is possible.",
             evidence="Yard dwell time is down to four days from five."),
    ],
}

# Human decisions: weeks ago (applied a day after that pass), shipment, domain,
# decision, note.
REVIEWS = [
    (3, "KL-1001", "logistics", "approved",
     "Agreed, the strike is real. Asking the forwarder for alternatives."),
    (2, "KL-1012", "political", "dismissed",
     "Opinion pieces only. Come back when there is a draft measure."),
    (2, "KL-1006", "tariff", "approved",
     "Known exposure. Finance is setting aside a contingency."),
    (3, "KL-1003", "logistics", "overridden",
     "Meridian confirmed they can truck to Rotterdam if needed. Not a threat yet."),
]
