#!/usr/bin/env python3
"""
What the offline atlas contains (docs/MAP-ATLAS-DESIGN.md). Data, not
logic: add a region or subdivision set here and rerun build_atlas.py.

Frames are given as a geographic box (west, south, east, north) in
degrees - east may exceed 180 for frames crossing the antimeridian -
plus an optional projection centre (lat, lon). When a region has no
box, its frame is derived from its member countries' main landmasses.

Members are Natural Earth ADM0_A3 codes, or ("SUBREGION"|"REGION_WB"|
"CONTINENT", value) selectors resolved against the admin-0 layer.
"""

CONTINENTS = [
    {"id": "africa", "title": "Africa", "continent": "Africa",
     "box": (-20, -36, 54, 38.5), "centre": (2, 17)},
    {"id": "antarctica", "title": "Antarctica", "continent": "Antarctica",
     "box": (-180, -90, 180, -60), "centre": (-90, 0)},
    {"id": "asia", "title": "Asia", "continent": "Asia",
     "box": (25, -11, 180, 78), "centre": (40, 95)},
    {"id": "europe", "title": "Europe", "continent": "Europe",
     "box": (-25, 34, 50, 72), "centre": (53, 15)},
    {"id": "north-america", "title": "North America", "continent": "North America",
     "box": (-170, 7, -50, 84), "centre": (47, -100)},
    {"id": "oceania", "title": "Oceania (Australia and the Pacific)", "continent": "Oceania",
     "box": (110, -48, 200, 2), "centre": (-22, 152)},
    {"id": "south-america", "title": "South America", "continent": "South America",
     "box": (-82, -56, -34, 13), "centre": (-20, -60)},
]

REGIONS = [
    # --- The Americas
    {"id": "central-america", "title": "Central America and Mexico", "group": "North America",
     "members": [("SUBREGION", "Central America")], "box": (-118, 7, -77, 33)},
    {"id": "caribbean", "title": "Caribbean", "group": "North America",
     "members": [("SUBREGION", "Caribbean")], "box": (-88, 9.5, -59, 27.5)},
    {"id": "great-lakes", "title": "Great Lakes", "group": "North America",
     "members": ["USA", "CAN"], "box": (-93, 40, -74, 50.5),
     "note": "A physical region shared by the United States and Canada."},
    {"id": "southern-cone", "title": "Southern Cone", "group": "South America",
     "members": ["ARG", "CHL", "URY", "PRY"], "box": (-76, -56, -48, -19)},
    # --- Europe
    {"id": "western-europe", "title": "Western Europe", "group": "Europe",
     "members": ["GBR", "IRL", "FRA", "BEL", "NLD", "LUX", "DEU", "CHE", "AUT", "LIE", "MCO",
                 "ESP", "PRT", "AND", "ITA", "SMR", "VAT", "MLT", "GIB", "IMN", "GGY", "JEY"],
     "box": (-12, 35, 18, 60)},
    {"id": "eastern-europe", "title": "Eastern Europe", "group": "Europe",
     "members": ["POL", "CZE", "SVK", "HUN", "ROU", "BGR", "MDA", "UKR", "BLR", "LTU", "LVA", "EST", "RUS"],
     "box": (12, 41, 45, 61),
     "note": "Russia is shown only as far east as the frame reaches; see the Russia and Europe maps."},
    {"id": "central-europe", "title": "Central Europe", "group": "Europe",
     "members": ["DEU", "POL", "CZE", "SVK", "AUT", "CHE", "LIE", "HUN", "SVN"],
     "box": (5, 45, 25, 55.5)},
    {"id": "scandinavia", "title": "Scandinavia and the Nordic countries", "group": "Europe",
     "members": ["NOR", "SWE", "DNK", "FIN", "ISL", "FRO", "ALD"], "box": (-25, 54, 32, 71.5),
     "note": "Svalbard (Norway) is outside this frame; see the Arctic and Norway maps."},
    {"id": "british-isles", "title": "British Isles", "group": "Europe",
     "members": ["GBR", "IRL", "IMN", "GGY", "JEY"], "box": (-11, 49.5, 2.5, 61)},
    {"id": "iberian-peninsula", "title": "Iberian Peninsula", "group": "Europe",
     "members": ["ESP", "PRT", "AND", "GIB"], "box": (-10, 35.5, 4.5, 44)},
    {"id": "benelux", "title": "Benelux", "group": "Europe",
     "members": ["BEL", "NLD", "LUX"], "box": (2, 49.3, 7.5, 53.7)},
    {"id": "baltic-states", "title": "Baltic States", "group": "Europe",
     "members": ["EST", "LVA", "LTU"], "box": (19.5, 53.5, 29, 60)},
    {"id": "balkans", "title": "Balkans", "group": "Europe",
     "members": ["SVN", "HRV", "BIH", "SRB", "KOS", "MNE", "MKD", "ALB", "BGR", "GRC", "ROU"],
     "box": (13, 34.5, 30, 47)},
    {"id": "alps", "title": "The Alps", "group": "Europe",
     "members": ["FRA", "CHE", "ITA", "AUT", "DEU", "SVN", "LIE", "MCO"], "box": (5, 43.5, 17, 48.5)},
    {"id": "mediterranean", "title": "Mediterranean Basin", "group": "Europe",
     "members": [], "box": (-7, 29, 37, 47)},
    # --- Africa
    {"id": "north-africa", "title": "North Africa", "group": "Africa",
     "members": [("SUBREGION", "Northern Africa")], "box": (-18, 15, 37, 38)},
    {"id": "sub-saharan-africa", "title": "Sub-Saharan Africa", "group": "Africa",
     "members": [("REGION_WB", "Sub-Saharan Africa")], "box": (-18, -36, 52, 22)},
    {"id": "west-africa", "title": "West Africa", "group": "Africa",
     "members": [("SUBREGION", "Western Africa")], "box": (-18, 3, 16, 25)},
    {"id": "east-africa", "title": "East Africa", "group": "Africa",
     "members": [("SUBREGION", "Eastern Africa")], "box": (28, -27, 58, 18)},
    {"id": "central-africa", "title": "Central Africa", "group": "Africa",
     "members": [("SUBREGION", "Middle Africa")], "box": (8, -18.5, 32, 23.5)},
    {"id": "southern-africa", "title": "Southern Africa", "group": "Africa",
     "members": [("SUBREGION", "Southern Africa"), "ZWE", "MOZ", "ZMB", "MWI"], "box": (11, -35.5, 41, -8)},
    {"id": "horn-of-africa", "title": "Horn of Africa", "group": "Africa",
     "members": ["ETH", "ERI", "DJI", "SOM", "SOL"], "box": (32, -2, 52, 18.5)},
    # --- Asia
    {"id": "middle-east", "title": "Middle East", "group": "Asia",
     "members": ["TUR", "SYR", "LBN", "ISR", "PSX", "JOR", "IRQ", "IRN", "SAU", "KWT", "BHR",
                 "QAT", "ARE", "OMN", "YEM", "EGY", "CYP", "CYN"], "box": (25, 12, 63, 42)},
    {"id": "levant", "title": "The Levant", "group": "Asia",
     "members": ["ISR", "PSX", "LBN", "SYR", "JOR", "CYP", "CYN"], "box": (32, 29, 42.5, 37.5)},
    {"id": "arabian-peninsula", "title": "Arabian Peninsula", "group": "Asia",
     "members": ["SAU", "YEM", "OMN", "ARE", "QAT", "BHR", "KWT"], "box": (34, 12, 60, 32.5)},
    {"id": "caucasus", "title": "Caucasus", "group": "Asia",
     "members": ["GEO", "ARM", "AZE"], "box": (37, 38, 51, 45)},
    {"id": "central-asia", "title": "Central Asia", "group": "Asia",
     "members": ["KAZ", "KGZ", "TJK", "TKM", "UZB"], "box": (46, 35, 88, 56)},
    {"id": "south-asia", "title": "South Asia", "group": "Asia",
     "members": ["AFG", "PAK", "IND", "NPL", "BTN", "BGD", "LKA", "MDV"], "box": (60, 4, 98, 38)},
    {"id": "himalaya", "title": "Himalaya and Tibetan Plateau", "group": "Asia",
     "members": ["NPL", "BTN", "IND", "CHN", "PAK"], "box": (72, 25, 98, 37)},
    {"id": "east-asia", "title": "East Asia", "group": "Asia",
     "members": ["CHN", "MNG", "PRK", "KOR", "JPN", "TWN", "HKG", "MAC"], "box": (73, 18, 146, 54)},
    {"id": "korean-peninsula", "title": "Korean Peninsula", "group": "Asia",
     "members": ["PRK", "KOR"], "box": (124, 33, 131, 43.2)},
    {"id": "southeast-asia", "title": "Southeast Asia", "group": "Asia",
     "members": [("SUBREGION", "South-Eastern Asia")], "box": (92, -11, 141, 28.5)},
    # --- Oceania
    {"id": "australia-new-zealand", "title": "Australia and New Zealand", "group": "Oceania",
     "members": ["AUS", "NZL"], "box": (110, -48, 180, -9)},
    {"id": "melanesia", "title": "Melanesia", "group": "Oceania",
     "members": [("SUBREGION", "Melanesia")], "box": (140, -23, 172, 0)},
    {"id": "micronesia", "title": "Micronesia", "group": "Oceania",
     "members": [("SUBREGION", "Micronesia")], "box": (130, -2, 180, 21)},
    {"id": "polynesia", "title": "Polynesia", "group": "Oceania",
     "members": [("SUBREGION", "Polynesia"), "NZL"], "box": (168, -48, 235, 24),
     "centre": (-15, -160)},
    # --- Polar
    {"id": "arctic", "title": "Arctic", "group": "Polar regions",
     "members": [], "box": (-180, 60, 180, 90), "centre": (90, 0)},
    {"id": "antarctic", "title": "Antarctic and Southern Ocean", "group": "Polar regions",
     "members": ["ATA", "ATF", "HMD", "SGS"], "box": (-180, -90, 180, -48), "centre": (-90, 0)},
]

# Countries/territories that are too small, too ambiguous or purely
# technical to deserve their own sheet. They still appear on every map
# that covers them.
COUNTRY_SKIP = {
    "BJN", "SER", "SCR", "BRI", "KAS", "SPI", "CNM", "USG", "WSB", "ESB", "KAB", "CSI", "ATC",
}

# Subnational sheets: country ADM0_A3 -> label for the set, and an
# optional allow-list of admin-1 names (None = all).
SUBNATIONAL = [
    {"country": "USA", "set": "United States - states", "names": None},
    {"country": "CAN", "set": "Canada - provinces and territories", "names": None},
    {"country": "AUS", "set": "Australia - states and territories",
     "names": ["Western Australia", "Northern Territory", "South Australia", "Queensland",
               "New South Wales", "Victoria", "Tasmania", "Australian Capital Territory"]},
]

# Multi-state subnational regions.
SUBNATIONAL_REGIONS = [
    {"id": "pacific-northwest", "title": "Pacific Northwest", "group": "United States",
     "country": "USA", "members": ["Washington", "Oregon", "Idaho"],
     "extra_highlight": [("CAN", "British Columbia")],
     "box": (-125.5, 41.5, -110.5, 51.5),
     "note": "Washington, Oregon and Idaho, with neighbouring British Columbia (often included as Cascadia)."},
    {"id": "new-england", "title": "New England", "group": "United States", "country": "USA",
     "members": ["Maine", "New Hampshire", "Vermont", "Massachusetts", "Rhode Island", "Connecticut"],
     "box": (-74.2, 40.8, -66.6, 47.6)},
    {"id": "us-southwest", "title": "American Southwest", "group": "United States", "country": "USA",
     "members": ["Arizona", "New Mexico", "Nevada", "Utah", "Colorado"], "box": (-120.5, 31, -101.5, 42.2)},
    {"id": "us-southeast", "title": "Southeastern United States", "group": "United States", "country": "USA",
     "members": ["Florida", "Georgia", "Alabama", "Mississippi", "South Carolina", "North Carolina", "Tennessee"],
     "box": (-92, 24.3, -75, 37)},
    {"id": "us-midwest", "title": "Midwestern United States", "group": "United States", "country": "USA",
     "members": ["Ohio", "Indiana", "Illinois", "Michigan", "Wisconsin", "Minnesota", "Iowa", "Missouri",
                 "North Dakota", "South Dakota", "Nebraska", "Kansas"], "box": (-104.3, 36, -80.3, 49.5)},
    {"id": "canadian-maritimes", "title": "Atlantic Canada", "group": "Canada", "country": "CAN",
     "members": ["Nova Scotia", "New Brunswick", "Prince Edward Island", "Newfoundland and Labrador"],
     "box": (-69.5, 43, -52, 60.5)},
]
