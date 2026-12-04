"""
Where a PCL page belongs in the Map Library's browsing groups
(docs/MAP-LIBRARY-DESIGN.md). PCL files pages under its own regions
("Americas", "Commonwealth"...); the library groups by continent, with
the United States and Canada split out by state/province.
"""
import re

GROUP_OF_REGION = {
    "World": "World", "Africa": "Africa", "Asia": "Asia", "Europe": "Europe",
    "Middle East": "Middle East", "Oceania": "Oceania", "Polar Regions": "Polar Regions",
    "United States": "United States",
}

CENTRAL_CARIB = {
    "Anguilla", "Antigua and Barbuda", "Aruba", "Bahamas", "The Bahamas", "Barbados", "Belize",
    "Bermuda", "British Virgin Islands", "Cayman Islands", "Costa Rica", "Cuba", "Dominica",
    "Dominican Republic", "El Salvador", "Grenada", "Guadeloupe", "Guatemala", "Haiti", "Honduras",
    "Jamaica", "Martinique", "Montserrat", "Netherlands Antilles", "Nicaragua", "Panama",
    "Puerto Rico", "Saint Kitts and Nevis", "St. Kitts and Nevis", "Saint Lucia", "St. Lucia",
    "Saint Vincent and the Grenadines", "St. Vincent and the Grenadines", "Trinidad and Tobago",
    "Turks and Caicos Islands", "Virgin Islands", "U.S. Virgin Islands", "Caribbean",
    "Central America", "Curacao", "Sint Maarten", "Caribbean Islands", "West Indies",
}
SOUTH_AMERICA = {
    "Argentina", "Bolivia", "Brazil", "Chile", "Colombia", "Ecuador", "Falkland Islands",
    "French Guiana", "Guyana", "Paraguay", "Peru", "Suriname", "Uruguay", "Venezuela",
    "South America", "Galapagos Islands",
}
NORTH_AMERICA = {"Canada", "Mexico", "Greenland", "North America", "Saint Pierre and Miquelon",
                 "United States"}
MIDDLE_EAST = {"Bahrain", "Iran", "Iraq", "Israel", "Jordan", "Kuwait", "Lebanon", "Oman", "Qatar",
               "Saudi Arabia", "Syria", "United Arab Emirates", "Yemen", "Gaza Strip", "West Bank",
               "Israel and Palestine", "Palestine", "Persian Gulf", "Middle East"}
FSU_EUROPE = {"Belarus", "Estonia", "Latvia", "Lithuania", "Moldova", "Ukraine", "Russia",
              "Baltic States"}
FSU_ASIA = {"Armenia", "Azerbaijan", "Georgia", "Kazakhstan", "Kyrgyzstan", "Tajikistan",
            "Turkmenistan", "Uzbekistan", "Caucasus", "Central Asia"}

CONTINENT_NAMES = {"Africa", "Asia", "Europe", "Middle East", "Americas", "North America",
                   "South America", "Central America", "Oceania", "Australia and the Pacific",
                   "Polar Regions", "Antarctica", "Arctic", "World", "Commonwealth of Independent States",
                   "Former Soviet Union", "United States", "Caribbean"}

US_STATES = {
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware",
    "Florida", "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky",
    "Louisiana", "Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi",
    "Missouri", "Montana", "Nebraska", "Nevada", "New Hampshire", "New Jersey", "New Mexico",
    "New York", "North Carolina", "North Dakota", "Ohio", "Oklahoma", "Oregon", "Pennsylvania",
    "Rhode Island", "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont",
    "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming", "District of Columbia",
    "Washington, D.C.", "Puerto Rico", "Guam", "American Samoa", "Northern Mariana Islands",
    "U.S. Virgin Islands",
}
CA_PROVINCES = {
    "Alberta", "British Columbia", "Manitoba", "New Brunswick", "Newfoundland and Labrador",
    "Newfoundland", "Nova Scotia", "Ontario", "Prince Edward Island", "Quebec", "Saskatchewan",
    "Northwest Territories", "Nunavut", "Yukon", "Yukon Territory",
}


def tidy(name):
    name = re.sub(r"\s+", " ", name or "").strip()
    name = re.sub(r"^(Maps of|Map of)\s+", "", name, flags=re.I)
    return name


def normalise_place(page_place, region):
    """-> {group, place, type, country} for one PCL page."""
    place = tidy(page_place) or region
    if region == "United States":
        if place in ("United States", "U.S.", "USA"):
            return {"group": "United States", "place": "United States", "type": "country",
                    "country": "United States"}
        return {"group": "United States", "place": place, "type": "state", "country": "United States"}
    if place in CA_PROVINCES:
        return {"group": "Canada", "place": place, "type": "province", "country": "Canada"}
    if place == "Canada":
        return {"group": "Canada", "place": "Canada", "type": "country", "country": "Canada"}
    if region == "Americas":
        if place in SOUTH_AMERICA:
            group = "South America"
        elif place in CENTRAL_CARIB:
            group = "Central America & Caribbean"
        else:
            group = "North America"
    elif region == "Former Soviet Union":
        group = "Asia" if place in FSU_ASIA else "Europe"
    elif place in MIDDLE_EAST:
        group = "Middle East"
    else:
        group = GROUP_OF_REGION.get(region, region)
    if place in CONTINENT_NAMES or place == region:
        ptype = "world" if group == "World" else "region"
        if place == "Americas":
            place, group = "The Americas", "North America"
        return {"group": group, "place": place, "type": ptype, "country": None}
    return {"group": group, "place": place, "type": "country", "country": place}


# Commons entries named a PNW place; file them where the same place's PCL
# maps already are, so one place never splits across two groups.
COMMONS_REMAP = {
    "Oregon": ("United States", "Oregon", "state"),
    "Portland, Oregon": ("United States", "Oregon", "state"),
    "Willamette Valley": ("United States", "Oregon", "state"),
    "Oregon Coast": ("United States", "Oregon", "state"),
    "Mount Hood": ("United States", "Oregon", "state"),
    "Crater Lake": ("United States", "Oregon", "state"),
    "Washington": ("United States", "Washington", "state"),
    "Seattle": ("United States", "Washington", "state"),
    "Puget Sound": ("United States", "Washington", "state"),
    "Mount St. Helens": ("United States", "Washington", "state"),
    "Mount Rainier": ("United States", "Washington", "state"),
    "Idaho": ("United States", "Idaho", "state"),
    "British Columbia": ("Canada", "British Columbia", "province"),
    "Lake Tahoe": ("Mountains, Rivers & Lakes", "Lake Tahoe", "feature"),
}


def remap_commons(c):
    r = COMMONS_REMAP.get(c.get("place"))
    if r:
        c = dict(c, group=r[0], place=r[1], place_type=r[2])
        if r[2] in ("state", "province"):
            c["country"] = "United States" if r[0] == "United States" else "Canada"
    return c
