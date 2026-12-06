#!/usr/bin/env python3
"""One-off builder for the us-or-portland-metro Local Information pack (2026-12-06 research)."""
import json, re, sys
V = "2026-12-06"
OUT = sys.argv[1]; ORRC = sys.argv[2]; NWR = sys.argv[3]
E = []
def add(cat, id, title, summary="", **kw):
    e = {"id": id, "category": cat, "title": title, "summary": summary}
    e.update(kw); e.setdefault("verified", V); e.setdefault("confidence", "high"); e.setdefault("status", "static")
    E.append(e); return e
def ph(label, number, kind="info", note=None):
    d = {"label": label, "number": number, "type": kind}
    if note: d["note"] = note
    return d
def src(name, url): return {"source": name, "source_url": url}

GRESH = src("City of Gresham", "https://www.greshamoregon.gov/")
# ---------------- Emergency & public safety ----------------
add("emergency", "em-911", "Emergency: 911", "Police, fire or medical emergency anywhere in the region (Oregon and Washington).",
    phones=[ph("Emergency", "911", "emergency")], essential=True, universal=True, area="All of Oregon and Washington",
    details="Call 911 when life or property is in immediate danger. If a call will not connect during a disaster, keep trying, or try a text message to family to relay. Know your location: cross streets, landmarks or the address.",
    **src("City of Portland Bureau of Emergency Communications", "https://www.portland.gov/911"), tags=["911", "police", "fire", "ambulance"])
add("emergency", "em-nonemergency", "Police non-emergency (all of Multnomah County)", "For crimes not in progress, noise, abandoned vehicles and similar reports in Portland, Gresham and the rest of Multnomah County.",
    phones=[ph("Non-emergency dispatch", "503-823-3333", "non-emergency")], essential=True, area="Multnomah County (incl. Gresham, Troutdale, Fairview, Wood Village)",
    details="Answered by Portland's Bureau of Emergency Communications (BOEC), which dispatches for agencies across Multnomah County. Gresham Police list the same number for non-emergency dispatch. If there is an immediate threat to life or property, call 911 instead.",
    **src("City of Portland - 911 / non-emergency", "https://www.portland.gov/911"), tags=["police", "non-emergency", "BOEC"])
add("emergency", "em-gresham-police", "Gresham Police Department", "City police for Gresham.",
    phones=[ph("General information", "503-618-2318"), ph("Non-emergency dispatch", "503-823-3333", "non-emergency")],
    address="1333 NW Eastman Parkway, Gresham, OR 97030", area="City of Gresham", **src("City of Gresham - Police", "https://www.greshamoregon.gov/police/"), tags=["police", "Gresham"])
add("emergency", "em-gresham-fire", "Gresham Fire & Emergency Services", "Fire and emergency medical response for Gresham (administration line - not for emergencies).",
    phones=[ph("Administration", "503-618-2355")], address="1333 NW Eastman Parkway, Gresham, OR 97030", area="City of Gresham and neighbouring east Multnomah County communities served under agreements (check the city's fire pages for exact coverage)",
    confidence="medium", **src("City of Gresham - Fire", "https://www.greshamoregon.gov/fire/"), tags=["fire", "EMS", "Gresham"])
add("emergency", "em-portland-fire", "Portland Fire & Rescue", "Fire and emergency medical response for the City of Portland (non-emergency line).",
    phones=[ph("Non-emergency / information", "503-823-3700")], area="City of Portland", **src("City of Portland - Fire & Rescue", "https://www.portland.gov/fire"), tags=["fire", "Portland"])
add("emergency", "em-mcso", "Multnomah County Sheriff's Office", "County law enforcement for unincorporated Multnomah County and some smaller cities by contract; also runs county search and rescue.",
    phones=[ph("Non-emergency", "503-823-3333", "non-emergency"), ph("Tip line", "503-988-0560"), ph("Records & vehicle releases", "503-988-7300")],
    area="Multnomah County", **src("Multnomah County Sheriff's Office - Contact", "https://www.mcso.us/contact-us"), tags=["sheriff", "police", "county"])
add("emergency", "em-sar", "Search and rescue (Multnomah County)", "Lost or injured people in the outdoors: call 911. The Sheriff's Office coordinates searches with its volunteer program MCSOSAR.",
    phones=[ph("Request search and rescue", "911", "emergency")], area="Multnomah County, including the Columbia River Gorge and west side of Mount Hood within the county",
    details="Sheriff's deputies trained as SAR coordinators lead searches; volunteers from the nonprofit MCSOSAR program do most of the field work. Other counties (Clackamas, Hood River, Clark WA) run their own SAR through their sheriffs - always start with 911.",
    **src("Multnomah County Sheriff's Office - Search & Rescue", "https://www.mcso.us/divisions/law-enforcement/search-rescue"), tags=["SAR", "lost hiker", "mountain"])
add("emergency", "em-mc-em", "Multnomah County Emergency Management", "Coordinates the county's disaster planning, emergency operations and severe-weather shelter decisions.",
    phones=[ph("County general information", "503-823-4000")], email="emergency.management@multco.us",
    address="501 SE Hawthorne Blvd, Suite 200, Portland, OR 97214", area="Multnomah County",
    details="Not a 911 or dispatch service. The office's contact page lists an email address and the county's general information line rather than a dedicated public phone number.",
    **src("Multnomah County - Emergency Management contact", "https://multco.us/em/emergency-management-contact-information"), tags=["emergency management", "county", "EOC"])
add("emergency", "em-pbem", "Portland Bureau of Emergency Management (PBEM)", "City of Portland emergency management; runs the NET volunteer program and BEECN sites.",
    phones=[ph("PBEM (listed on city page)", "503-823-4375"), ph("Portland 311 / general information", "503-823-4000")],
    area="City of Portland", **src("City of Portland - PBEM", "https://www.portland.gov/pbem"), tags=["emergency management", "Portland"])
add("emergency", "em-oem", "Oregon Department of Emergency Management (OEM)", "State emergency management agency; coordinates statewide disaster response and runs the Be 2 Weeks Ready program.",
    phones=[ph("Main line", "503-378-2911")], address="Salem, OR 97302 (state office)", area="State of Oregon",
    **src("Oregon Department of Emergency Management", "https://www.oregon.gov/oem/Pages/default.aspx"), tags=["state", "OEM", "2 weeks ready"])
add("emergency", "em-clackamas", "Clackamas County Disaster Management", "Emergency management for Clackamas County (Happy Valley, Damascus, Sandy, Oregon City, Mount Hood corridor).",
    phones=[ph("Main line", "503-655-8378")], address="1710 Red Soils Ct, Ste 225, Oregon City, OR 97045", area="Clackamas County",
    **src("Clackamas County Disaster Management", "https://www.clackamas.us/dm"), tags=["emergency management", "Clackamas"])
add("emergency", "em-cresa", "CRESA - Clark Regional Emergency Services Agency (WA)", "911 dispatch and emergency management for Clark County, Washington (Vancouver, Camas, Washougal, Battle Ground).",
    phones=[ph("Main line", "360-737-1911")], email="cresa@cresa.wa.gov", address="710 W 13th St, Vancouver, WA 98660", area="Clark County, Washington",
    **src("CRESA - Contact", "https://cresa.wa.gov/contact"), tags=["Washington", "Vancouver", "emergency management", "911"])
add("emergency", "em-publicalerts", "PublicAlerts - Portland-area emergency alerts", "Opt-in voice, text and email alerts from Portland-area counties and cities. Sign up (or update your address) when you have internet access.",
    links=[{"label": "publicalerts.org", "url": "https://www.publicalerts.org/"}], area="Portland metro (Oregon) and Clark County (WA)", essential=True,
    details="Phones also receive Wireless Emergency Alerts (WEA) automatically, including USGS ShakeAlert earthquake warnings, if government alerts are switched on: iPhone - Settings > Notifications > Government Alerts; Android - search Settings for 'Emergency alerts' and enable Extreme, Severe and Public Safety messages. A NOAA Weather Radio (see Radio) works when cell networks are down.",
    **src("PublicAlerts.org", "https://www.publicalerts.org/"), tags=["alerts", "WEA", "ShakeAlert", "sign up"])
add("emergency", "em-redcross", "American Red Cross - Cascades Region (Portland)", "Disaster relief (home fires, sheltering after disasters), blood donation, preparedness classes.",
    phones=[ph("Portland office", "503-284-1234")], address="3131 N Vancouver Ave, Portland, OR 97227", area="Oregon and SW Washington",
    **src("American Red Cross - Oregon", "https://www.redcross.org/local/oregon.html"), tags=["Red Cross", "disaster relief", "shelter"])
add("emergency", "em-fema", "FEMA disaster assistance", "After a federally declared disaster, apply for individual assistance online or by phone.",
    phones=[ph("FEMA Helpline", "1-800-621-3362")], links=[{"label": "DisasterAssistance.gov", "url": "https://www.disasterassistance.gov/"}], area="United States",
    details="Assistance is only available for areas included in a federal disaster declaration. Keep photos of damage and receipts.", universal=True,
    **src("DisasterAssistance.gov", "https://www.disasterassistance.gov/"), tags=["FEMA", "disaster assistance", "recovery"])
add("emergency", "em-net", "Portland Neighborhood Emergency Teams (NET)", "Portland residents trained by PBEM and Portland Fire & Rescue to help their own neighbourhoods after a disaster.",
    area="City of Portland", details="NET volunteers run weekly amateur-radio practice nets (see Radio: 'Portland NET radio nets'). Outside Portland, look for CERT programs run by your city or county.",
    **src("City of Portland - Neighborhood Emergency Teams", "https://www.portland.gov/pbem/neighborhood-emergency-teams"), tags=["NET", "CERT", "volunteer"])
add("emergency", "em-beecn", "BEECN - Basic Earthquake Emergency Communication Nodes", "After a major earthquake, if phones do not work, go to your nearest Portland BEECN site to report emergencies or damage; trained volunteers relay by radio.",
    email="beecn@portlandoregon.gov", area="City of Portland", status="event-activated", confidence="medium",
    details="BEECN sites are only staffed after a large earthquake - they are not shelters and are not staffed day to day. The list of site locations is not yet stored on this PirateBox (gap): look it up on portland.gov while you have internet.",
    **src("City of Portland - BEECN", "https://www.portland.gov/pbem/beecn"), tags=["earthquake", "radio", "Portland"])
add("emergency", "em-animal-services", "Multnomah County Animal Services", "Lost and found pets, animal welfare, stray and dangerous animals.",
    phones=[ph("Main line", "503-988-7387", note="503-988-PETS")], address="1700 W Historic Columbia River Hwy, Troutdale, OR 97060", area="Multnomah County",
    details="Hours vary between sources - call before visiting. The county is planning a replacement facility, so the address may change.", confidence="medium",
    **src("Multnomah County (via 211info listing and county pages)", "https://multco.us/node/611216"), tags=["animals", "pets", "lost pet"])
add("emergency", "em-dovelewis", "DoveLewis Emergency Animal Hospital (24/7)", "Nonprofit 24-hour emergency and critical care for animals.",
    phones=[ph("24/7", "503-228-7281")], address="1945 NW Pettygrove St, Portland, OR 97209", area="Portland metro",
    **src("DoveLewis", "https://www.dovelewis.org/"), tags=["animals", "veterinary", "emergency vet"])

# ---------------- Medical ----------------
def hosp(id, name, addr, phones, area, url, srcname, extra="", **kw):
    add("medical", id, name, kw.pop("summary", "Hospital with an emergency department.") , phones=phones, address=addr, area=area,
        details=("Directory information only - this does not mean the hospital is open, accepting patients or operating normally during an emergency. In an emergency call 911. " + extra).strip(),
        tags=["hospital", "emergency department"] + kw.pop("tags", []), **src(srcname, url), **kw)
hosp("med-mount-hood", "Legacy Mount Hood Medical Center", "24800 SE Stark St, Gresham, OR 97030", [ph("Main", "503-674-1122")], "Gresham / east Multnomah County",
     "https://www.legacyhealth.org/Doctors-and-Locations/hospitals/legacy-mount-hood-medical-center", "Legacy Health", "The emergency entrance is on the northwest side of the hospital off Stark Street.", essential=True, tags=["Gresham"])
hosp("med-adventist", "Adventist Health Portland", "10123 SE Market St, Portland, OR 97216", [ph("Main hospital", "503-257-2500")], "East Portland",
     "https://adventisthealth.org/portland/contact-us", "Adventist Health Portland - Contact")
hosp("med-ohsu", "OHSU Hospital", "3181 SW Sam Jackson Park Rd, Portland, OR 97239", [ph("General information", "503-494-8311")], "Portland (Marquam Hill)",
     "https://www.ohsu.edu/trauma-center/patients", "OHSU", "One of Oregon's two Level I trauma centers. Doernbecher Children's Hospital is on the same campus.", summary="Academic hospital; Level I trauma center.", tags=["trauma center", "children"])
hosp("med-emanuel", "Legacy Emanuel Medical Center", "2801 N Gantenbein Ave, Portland, OR 97227", [ph("Main", "503-413-2200")], "North / Northeast Portland",
     "https://www.legacyhealth.org/Doctors-and-Locations/hospitals/legacy-emanuel-medical-center", "Legacy Health", "Level I trauma center (the other is OHSU). Randall Children's Hospital is on the same campus.", summary="Hospital; Level I trauma center; Randall Children's Hospital on campus.", tags=["trauma center", "children"], confidence="medium")
hosp("med-goodsam", "Legacy Good Samaritan Medical Center", "1015 NW 22nd Ave, Portland, OR 97210", [ph("Main", "503-413-7711")], "Northwest Portland",
     "https://www.legacyhealth.org/Doctors-and-Locations/hospitals/legacy-good-samaritan-medical-center", "Legacy Health")
hosp("med-providence-portland", "Providence Portland Medical Center", "4805 NE Glisan St, Portland, OR 97213", [ph("Main", "503-215-1111")], "Northeast Portland",
     "https://www.providence.org/locations/or/portland-medical-center", "Providence")
hosp("med-st-vincent", "Providence St. Vincent Medical Center", "9205 SW Barnes Rd, Portland, OR 97225", [ph("Main", "503-216-1234")], "West Portland / Beaverton",
     "https://www.providence.org/locations/or/st-vincent-medical-center", "Providence")
hosp("med-milwaukie", "Providence Milwaukie Hospital", "10150 SE 32nd Ave, Milwaukie, OR 97222", [ph("Main", "503-513-8300")], "Milwaukie / north Clackamas County",
     "https://www.providence.org/locations/or/milwaukie-hospital", "Providence")
hosp("med-sunnyside", "Kaiser Permanente Sunnyside Medical Center", "10180 SE Sunnyside Rd, Clackamas, OR 97015", [ph("Main", "503-652-2880")], "Clackamas / Happy Valley",
     "https://healthy.kaiserpermanente.org/oregon-washington/facilities/kaiser-permanente-sunnyside-medical-center-100249", "Kaiser Permanente", "The emergency department treats everyone, not only Kaiser members.", confidence="medium")
hosp("med-peacehealth-sw", "PeaceHealth Southwest Medical Center", "400 NE Mother Joseph Pl, Vancouver, WA 98664", [ph("Main", "360-514-2000")], "Vancouver, WA",
     "https://www.peacehealth.org/southwest/phone-directory", "PeaceHealth (phone directory)", tags=["Washington"], confidence="medium")
hosp("med-salmon-creek", "Legacy Salmon Creek Medical Center", "2211 NE 139th St, Vancouver, WA 98686", [ph("Main", "360-487-1000")], "North Vancouver / Clark County, WA",
     "https://www.legacyhealth.org/Doctors-and-Locations/hospitals/legacy-salmon-creek-medical-center", "Legacy Health", tags=["Washington"])
hosp("med-va", "VA Portland Health Care System - Portland VA Medical Center", "3710 SW US Veterans Hospital Rd, Portland, OR 97239", [ph("Emergency department", "503-721-7803")], "Portland (Marquam Hill)",
     "https://www.va.gov/portland-health-care/locations/portland-va-medical-center/", "U.S. Department of Veterans Affairs", "Primarily serves enrolled veterans.", summary="Veterans hospital with an emergency department.", tags=["veterans"], confidence="medium")
add("medical", "med-988", "988 Suicide & Crisis Lifeline", "Call or text 988 for a mental-health, suicide or substance-use crisis. Free, confidential, 24/7.",
    phones=[ph("Call or text", "988", "emergency")], essential=True, universal=True, area="United States",
    **src("Multnomah County - Mental health crisis services", "https://multco.us/behavioral-health/mental-health-crisis-intervention"), tags=["crisis", "mental health", "suicide"])
add("medical", "med-mc-crisis", "Multnomah County Behavioral Health Call Center (24/7)", "Mental-health crisis line; can send the Project Respond mobile crisis team.",
    phones=[ph("24/7 crisis line", "503-988-4888", "emergency")], essential=True, area="Multnomah County",
    details="Free and confidential. For other counties: Clackamas 503-655-8585; Washington County 503-291-9111; Clark County WA 360-696-9560 or 1-800-626-8137.",
    **src("Multnomah County - Mental health crisis services", "https://multco.us/behavioral-health/mental-health-crisis-intervention"), tags=["crisis", "mental health"])
add("medical", "med-county-crisis", "County crisis lines (Clackamas, Washington, Clark)", "Crisis lines for neighbouring counties.",
    phones=[ph("Clackamas County", "503-655-8585", "emergency"), ph("Washington County (OR)", "503-291-9111", "emergency"), ph("Clark County (WA)", "360-696-9560", "emergency"), ph("Clark County (WA) toll-free", "1-800-626-8137", "emergency")],
    area="Clackamas, Washington (OR) and Clark (WA) counties", **src("Multnomah County - Mental health crisis services", "https://multco.us/behavioral-health/mental-health-crisis-intervention"), tags=["crisis", "mental health"])
add("medical", "med-walkin", "Cascadia Health - Mental Health Urgent Walk-in Clinic", "In-person behavioural-health crisis care at no cost.",
    address="4212 SE Division St, Portland, OR 97206", area="Portland metro", confidence="medium",
    details="Listed by Multnomah County as its urgent walk-in clinic. Hours not stored here - call 503-988-4888 first if you can.",
    **src("Multnomah County - Mental health crisis services", "https://multco.us/behavioral-health/mental-health-crisis-intervention"), tags=["crisis", "walk-in"])
add("medical", "med-poison", "Oregon Poison Center", "Poisoning, overdose, chemical or carbon-monoxide exposure questions. Free, confidential, 24/7.",
    phones=[ph("Poison Help", "1-800-222-1222", "emergency")], essential=True, universal=True, area="United States (routes to the regional center)",
    details="If the person is unconscious, having a seizure or trouble breathing, call 911 first.",
    **src("Oregon Poison Center", "https://www.oregonpoison.org/"), tags=["poison", "overdose", "carbon monoxide"])
add("medical", "med-mc-health", "Multnomah County Health Department", "Public health: disease outbreaks, immunizations, environmental health and community health clinics.",
    phones=[ph("Health Department", "503-988-3674")], area="Multnomah County", **src("Multnomah County Health Department", "https://multco.us/health"), tags=["public health"])

# ---------------- Shelter & assistance ----------------
add("shelter", "sh-211", "211info - find shelter, food and help", "Dial 211 to find shelters, warming and cooling spaces, food, rent and utility help, and other services in Oregon and SW Washington.",
    phones=[ph("Dial", "211"), ph("Toll-free (if 211 won't connect, e.g. VoIP)", "866-698-6155")], essential=True, area="Oregon and SW Washington",
    details="Core hours Mon-Fri 8 am-6 pm; operations expand during emergency incidents and severe weather. Text your ZIP code to 898211 (Mon-Fri 9 am-5 pm). TTY: dial 711 then 866-698-6155. Interpreters available.",
    **src("211info - Contact", "https://211info.org/contact-us/"), tags=["211", "shelter", "food", "help"])
add("shelter", "sh-severe-weather", "Multnomah County severe-weather shelters (activated only in severe cold)", "Extra warming shelters open only when the county and City of Portland activate them for dangerous winter weather.",
    phones=[ph("Find open shelters and free rides", "211")], status="event-activated", area="Multnomah County",
    details="Activation is decided daily by county and city officials after a National Weather Service briefing, based on forecast temperature, wind chill, precipitation and other factors. Shelter locations change from event to event, so none are listed here - when activated, 211info lists open sites and arranges free transportation. Year-round shelter beds operate separately. Check multco.us/care-when-its-cold when online.",
    **src("Multnomah County - Care when it's cold", "https://multco.us/care-when-its-cold"), tags=["warming", "shelter", "cold"], confidence="medium")
add("shelter", "sh-cooling", "Cooling centers (activated during heat)", "Cooling centers open during heat events. Locations change each time.",
    phones=[ph("Find a cooling center", "211")], status="event-activated", area="Gresham / Multnomah County",
    details="The City of Gresham directs residents to 211 or 211info.org for current cooling-center information. Libraries and other air-conditioned public buildings may be used, but only when officially announced.",
    **src("City of Gresham - Severe Weather", "https://greshamoregon.gov/severe-weather"), tags=["heat", "cooling"])
add("shelter", "sh-food-bank", "Oregon Food Bank", "Regional food bank supplying pantries and free food markets. Find a pantry with the Food Finder or by calling 211.",
    phones=[ph("Main line", "503-282-0555")], address="7900 NE 33rd Dr, Portland, OR 97211", area="Oregon and Clark County, WA", confidence="medium",
    details="No food is handed out at the warehouse - go to a partner pantry or free food market. Search the Food Finder by ZIP code when online, or ask 211.",
    **src("211info listing for Oregon Food Bank / Oregon Department of Human Services", "https://www.oregon.gov/odhs/food/pages/default.aspx"), tags=["food", "pantry"])
add("shelter", "sh-snap", "SNAP and food benefits (Oregon)", "Oregon's food benefits (SNAP) and emergency food resources are run by the Oregon Department of Human Services.",
    links=[{"label": "oregon.gov/odhs/food", "url": "https://www.oregon.gov/odhs/food/"}], area="Oregon", confidence="medium",
    details="After a disaster, a Disaster SNAP (D-SNAP) program may be announced for affected areas.",
    **src("Oregon Department of Human Services - Food", "https://www.oregon.gov/odhs/food/"), tags=["food", "SNAP", "benefits"])
add("shelter", "sh-sandbags", "Gresham sandbag station (seasonal)", "Sandbags for Gresham residents and homeowners during the rainy season, typically November to April.",
    status="seasonal", area="City of Gresham", details="Open only in season and when announced; the location is published on the city's sandbag station page.",
    **src("City of Gresham - Severe Weather", "https://greshamoregon.gov/severe-weather"), tags=["flood", "sandbags"])

# ---------------- Utilities ----------------
add("utilities", "ut-pge", "Portland General Electric (PGE) - power outages", "Electric utility for Gresham and much of the Portland metro area.",
    phones=[ph("Report an outage", "503-464-7777", "24h"), ph("Outages (toll-free)", "800-544-1795", "24h"), ph("Tree or limb on a power line", "1-800-542-8818", "24h"), ph("Customer service", "503-228-6322")],
    essential=True, area="Gresham, most of Portland and much of the metro area",
    details="Stay at least 10 metres (35 ft) from downed lines and anything touching them, and call 911 if a line is down and sparking or blocking a road. PGE's online outage map needs internet.",
    **src("PGE - Outages", "https://portlandgeneral.com/outages"), tags=["power", "outage", "electric"])
add("utilities", "ut-pacific", "Pacific Power - outages", "Electric utility for parts of the Portland area and much of Oregon outside PGE territory.",
    phones=[ph("Report an outage", "1-877-508-5088", "24h")], area="Pacific Power service areas", confidence="medium",
    **src("Pacific Power - Outages & safety", "https://www.pacificpower.net/outages-safety.html"), tags=["power", "outage"])
add("utilities", "ut-clark-pud", "Clark Public Utilities (WA) - outages", "Electric utility for Clark County, Washington.",
    phones=[ph("PowerLine outage reporting", "360-992-8000", "24h"), ph("Live representative 24/7", "360-992-3000", "24h")], area="Clark County, WA",
    details="Cordless landline phones need mains power - use a corded phone or mobile during an outage.",
    **src("Clark Public Utilities - Outages & safety", "https://www.clarkpublicutilities.com/outages-safety/"), tags=["power", "outage", "Washington"])
add("utilities", "ut-nwnatural", "NW Natural - gas leak / smell of gas", "If you smell gas: leave immediately, then call 911 and NW Natural's 24-hour emergency line from outside.",
    phones=[ph("24-hour gas emergency", "800-882-3377", "emergency"), ph("Customer service", "800-422-4012")], essential=True, area="NW Natural service area (most of the Portland metro and NW Oregon, SW Washington)",
    details="Do not search for the leak, use light switches, phones or anything that could spark inside. Only shut off gas at the meter if you smell gas or hear a leak - once off, only the utility should turn it back on.",
    **src("NW Natural - Smell natural gas", "https://www.nwnatural.com/safety/smell-natural-gas"), tags=["gas", "leak", "natural gas"])
add("utilities", "ut-gresham-water", "City of Gresham Water Operations", "Water main breaks, hydrant leaks, flooding in the street, trees blocking city roads.",
    phones=[ph("Mon-Fri 7:30 am-4:30 pm", "503-618-2626"), ph("Evenings and weekends", "503-661-3906", "24h")], area="City of Gresham water service area",
    details="Gresham's tap water is already treated - water you store from the tap does not need bleach. Call Water Operations before working on your meter shut-off.",
    **src("City of Gresham - Severe Weather (Water Pipes)", "https://greshamoregon.gov/severe-weather"), tags=["water", "main break", "Gresham"])
add("utilities", "ut-rockwood", "Rockwood Water PUD", "Water provider for parts of west Gresham, Fairview and Wood Village.",
    phones=[ph("Office (after-hours emergencies: follow on-call instructions)", "503-665-4179")], area="Rockwood Water PUD service area", confidence="medium",
    **src("Rockwood Water PUD", "https://www.rwpud.org/"), tags=["water"])
add("utilities", "ut-portland-water", "Portland Water Bureau", "Water main breaks, sudden loss of water, water in the street (24-hour line).",
    phones=[ph("24-hour water emergencies", "503-823-4874", "24h"), ph("Customer service", "503-823-7770"), ph("Water quality line", "503-823-7525")], area="City of Portland and wholesale customers",
    **src("City of Portland - Water", "https://www.portland.gov/water/main-breaks"), tags=["water", "main break", "Portland"], confidence="medium")
add("utilities", "ut-boil-water", "Boil-water and drinking-water advisories", "Advisories come from your water provider; Oregon Health Authority Drinking Water Services publishes current advisories.",
    links=[{"label": "yourwater.oregon.gov", "url": "https://yourwater.oregon.gov/"}], area="Oregon",
    details="During an advisory, bring water to a rolling boil for 1 minute, or use stored or bottled water. If you cannot boil, the PublicAlerts guidance for clear water is 8 drops of unscented household bleach per gallon, mixed, then left 30 minutes.",
    **src("Oregon Health Authority - Drinking Water Services", "https://yourwater.oregon.gov/"), tags=["boil water", "drinking water"], confidence="medium")
add("utilities", "ut-gresham-garbage", "Gresham garbage haulers", "During storms, collection may be delayed; missed pickups are collected the following week at no extra cost.",
    phones=[ph("Arrow Sanitary", "503-257-1331"), ph("Gresham Sanitary", "503-665-2424"), ph("Hoodview Disposal", "503-668-8300"), ph("Rockwood Solid Waste", "503-666-3488"), ph("Waste Management", "1-800-808-5901")],
    area="City of Gresham", **src("City of Gresham - Severe Weather", "https://greshamoregon.gov/severe-weather"), tags=["garbage", "recycling"])
add("utilities", "ut-811", "Call 811 before you dig", "Free utility locate service before digging (fences, posts, trenches).",
    phones=[ph("Utility locates", "811")], universal=True, area="United States", confidence="medium",
    **src("Common Ground Alliance - national 811", "https://call811.com/"), tags=["811", "digging"])
add("utilities", "ut-telecom", "Phone and internet outages", "When networks are congested, text instead of calling, keep calls short, and keep 911 lines free for emergencies.",
    area="All", universal=True, confidence="medium",
    details="Report outages to your own carrier. Cordless landline phones and many internet phones stop working without power - keep a corded phone or a charged mobile. PirateBox keeps working on its own Wi-Fi with no internet.",
    **src("PirateBox guidance (general practice)", ""), tags=["phone", "internet", "outage"])

# ---------------- Transportation ----------------
add("transport", "tr-trimet", "TriMet (buses, MAX light rail)", "Public transit for the Portland metro area; MAX Blue Line serves Gresham.",
    phones=[ph("Trip info & customer service (call or text)", "503-238-7433", note="503-238-RIDE")], area="Portland metro (Oregon)",
    details="For an emergency on a vehicle or at a stop, call 911 or tell a TriMet employee.", links=[{"label": "trimet.org", "url": "https://trimet.org/"}],
    **src("TriMet support", "https://support.trimet.org/hc/en-us/articles/4417273720731-How-do-I-contact-Customer-Service"), tags=["transit", "bus", "MAX"])
add("transport", "tr-ctran", "C-TRAN (Clark County, WA)", "Public transit for Vancouver and Clark County, Washington.",
    phones=[ph("Customer service", "360-695-0123")], area="Clark County, WA", **src("C-TRAN", "https://www.c-tran.com/"), tags=["transit", "Vancouver"])
add("transport", "tr-tripcheck", "ODOT TripCheck - Oregon road conditions", "Road closures, chain requirements, mountain passes, cameras.",
    phones=[ph("Road & weather conditions (in Oregon)", "511"), ph("Road & weather conditions (toll-free)", "800-977-6368")], essential=True, area="Oregon",
    links=[{"label": "tripcheck.com", "url": "https://www.tripcheck.com/"}], details="Check before crossing Mount Hood (US-26) or the Gorge (I-84) in winter. Chains or traction tires may be required.",
    **src("ODOT TripCheck", "https://www.tripcheck.com/"), tags=["roads", "closures", "511"], confidence="medium")
add("transport", "tr-wsdot", "WSDOT - Washington road conditions", "Washington State traveller information, including I-5, I-205 and SR-14.",
    phones=[ph("Traveller information (in Washington)", "511")], area="Washington", links=[{"label": "wsdot.wa.gov", "url": "https://wsdot.wa.gov/travel/real-time/map"}],
    confidence="medium", **src("WSDOT", "https://wsdot.wa.gov/travel/real-time/map"), tags=["roads", "Washington", "511"])
add("transport", "tr-gresham-roads", "Gresham winter road priorities", "Gresham treats and plows streets in priority order during snow and ice.",
    area="City of Gresham",
    details="Priority 1: hospital and emergency routes, arterial streets and bridges. Priority 2: through and collector streets and steep grades. Priority 3: residential streets, cul-de-sacs and dead ends - these may not be treated in a severe event. Report a tree blocking a road: 503-618-2626 (business hours) or 503-661-3906 (after hours).",
    **src("City of Gresham - Severe Weather", "https://greshamoregon.gov/severe-weather"), tags=["snow", "ice", "plow"])
add("transport", "tr-pdx", "Portland International Airport (PDX)", "Flight delays and cancellations: check with your airline.",
    links=[{"label": "flypdx.com", "url": "https://www.flypdx.com/"}], area="Portland", confidence="medium", **src("Port of Portland - PDX", "https://www.flypdx.com/"), tags=["airport", "flights"])

# ---------------- Weather & hazards ----------------
add("weather", "wx-nws-pqr", "National Weather Service - Portland forecast office", "Issues forecasts, watches and warnings for NW Oregon and SW Washington.",
    phones=[ph("Office", "(503) 261-9246")], address="5241 NE 122nd Ave, Portland, OR 97230", area="NW Oregon and SW Washington",
    details="PirateBox's Situation Room shows the latest official alerts and forecasts it synchronised (FieldSync); when offline, those are the last copies received. NOAA Weather Radio (Radio section) carries live broadcasts.",
    links=[{"label": "Situation Room (last synchronised alerts and forecast)", "url": "/utility/fieldtools/"}],
    **src("NWS Portland", "https://www.weather.gov/pqr/"), tags=["weather", "NWS", "forecast"])
add("weather", "wx-cvo", "USGS Cascades Volcano Observatory", "Monitors Mount Hood, Mount St. Helens and other Cascade volcanoes; issues volcano alerts.",
    area="Pacific Northwest", details="Located in Vancouver, WA. Volcano alerts also reach the public through emergency management and NWS ashfall advisories.",
    links=[{"label": "usgs.gov/observatories/cvo", "url": "https://www.usgs.gov/observatories/cvo"}], confidence="medium",
    **src("USGS Cascades Volcano Observatory", "https://www.usgs.gov/observatories/cvo"), tags=["volcano", "Mount Hood", "Mount St. Helens"])
add("weather", "wx-hazard-maps", "Hazard maps to check while online", "Look up flood, landslide, earthquake and wildfire risk for an address before you need it.",
    area="Oregon / Washington",
    details="Oregon HazVu (DOGAMI) shows earthquake shaking, liquefaction, landslide and flood hazards; FEMA flood maps show flood zones; Washington flood maps cover Clark County. These are online tools - note the results for your home and work on paper or in PirateBox's logbook.",
    **src("PublicAlerts - Flooding and land movement", "https://www.publicalerts.org/flooding-and-land-movement"), tags=["hazard map", "flood", "landslide"], confidence="medium")

# ---------------- Community & government ----------------
add("community", "co-gresham", "City of Gresham - City Hall", "City services, permits, utilities billing, parks and reporting issues (potholes, graffiti, streetlights).",
    phones=[ph("Main line", "503-618-3000")], address="1333 NW Eastman Parkway, Gresham, OR 97030", essential=True, area="City of Gresham",
    **src("City of Gresham", "https://www.greshamoregon.gov/"), tags=["city hall", "Gresham", "government"])
add("community", "co-multco", "Multnomah County / City of Portland information line (311)", "General information for county and City of Portland services.",
    phones=[ph("311 / general information", "503-823-4000"), ph("Oregon Relay Service", "711")], address="Multnomah County: 501 SE Hawthorne Blvd, Portland, OR 97214", area="Multnomah County / Portland",
    **src("Multnomah County / City of Portland", "https://www.portland.gov/911"), tags=["311", "county", "Portland"])
add("community", "co-troutdale", "City of Troutdale", "City hall for Troutdale.", phones=[ph("Main line", "503-665-5175")], area="Troutdale", confidence="medium",
    **src("City of Troutdale", "https://www.troutdaleoregon.gov/"), tags=["Troutdale", "government"])
add("community", "co-fairview", "City of Fairview", "City hall for Fairview.", phones=[ph("Main line", "503-665-7929")], area="Fairview", confidence="medium",
    **src("City of Fairview", "https://www.fairvieworegon.gov/"), tags=["Fairview", "government"])
LIB = src("Multnomah County Library - Hours and locations", "https://multcolib.org/hours-and-locations")
for id, nm, ad, area, extra in [
    ("co-lib-eastcounty", "East County Library", "475 NW Division St, Gresham, OR 97030", "Gresham", "The county's large east-county library (listed on the City of Gresham's library page)."),
    ("co-lib-rockwood", "Rockwood Library", "17917 SE Stark St, Portland, OR 97233", "Rockwood / west Gresham", ""),
    ("co-lib-troutdale", "Troutdale Library", "2451 SW Cherry Park Rd, Troutdale, OR 97060", "Troutdale", ""),
    ("co-lib-fairview", "Fairview-Columbia Library", "1520 NE Village St, Fairview, OR 97024", "Fairview", ""),
    ("co-lib-midland", "Midland Library", "805 SE 122nd Ave, Portland, OR 97233", "East Portland", ""),
    ("co-lib-central", "Central Library", "801 SW 10th Ave, Portland, OR 97205", "Downtown Portland", "")]:
    add("community", id, nm, "Multnomah County Library branch: books, computers, Wi-Fi, printing, community programs.", address=ad, area=area,
        details=(extra + " Hours change - check the library website when online. Libraries are not emergency shelters unless officially announced.").strip(), tags=["library", "Wi-Fi", "computers"], **LIB)
add("community", "co-geography", "Regional geography at a glance", "Gresham sits on the east side of the Portland metro area, between the Columbia River to the north and the Cascade foothills to the east.",
    area="Portland metro", confidence="medium",
    details="Portland lies where the Willamette River meets the Columbia River; the Columbia forms most of the Oregon-Washington border, with Vancouver, WA directly across it. East of Gresham the Columbia River Gorge (I-84, Historic Columbia River Highway) cuts through the Cascades; Mount Hood rises to the east-southeast (US-26), and Mount St. Helens lies to the north-northeast in Washington. The Coast Range and Pacific coast are about 1.5-2 hours west. Weather often arrives from the Pacific; east winds through the Gorge bring the area's coldest winter storms and ice.",
    **src("Natural Earth basemap and general geography (PirateBox summary)", ""), tags=["geography", "Columbia River", "Willamette", "Mount Hood"])

# ---------------- Preparedness ----------------
PA = "PublicAlerts.org"
def guide(id, title, summary, before, during, after, url, extra_src=None, essential=False, tags=()):
    s = src(extra_src or PA, url)
    add("preparedness", id, title, summary, guide={"before": before, "during": during, "after": after}, essential=essential, area="Pacific Northwest", tags=list(tags), **s)
guide("pr-earthquake", "Earthquakes and the Cascadia Subduction Zone", "The Pacific Northwest faces a future magnitude 9 Cascadia earthquake as well as smaller local quakes. Shaking can last minutes and services may be out for weeks.",
      ["Be 2 Weeks Ready: food, water (1 gallon per person per day for 14 days), medicines, a way to cook, light and an emergency toilet.", "Secure tall furniture, water heaters and heavy objects; know where your gas meter shut-off is.", "Turn on phone emergency alerts so USGS ShakeAlert can warn you seconds before shaking.", "Practise Drop, Cover and Hold On at home and work."],
      ["Drop, Cover and Hold On under a sturdy table, holding on until shaking stops. No table: cover your head and neck with your arms.", "Do not run outside, stand in a doorway or move to other rooms - falling objects and building exteriors cause most injuries.", "In bed: stay there, face down, pillow over your head. Driving: pull over away from overpasses and power lines and set the brake.", "At the coast: as soon as shaking eases, walk to high ground - a tsunami may arrive within minutes, do not wait for a warning."],
      ["Expect aftershocks. Check for injuries, fires and gas leaks; leave if you smell gas.", "Use text messages instead of calls; in Portland, BEECN sites may be staffed for reporting emergencies.", "Do not drink tap water until your provider says it is safe; use stored water.", "Check on neighbours, especially older adults and people living alone."],
      "https://www.publicalerts.org/earthquakes", essential=True, tags=["earthquake", "Cascadia", "ShakeAlert"])
guide("pr-wildfire", "Wildfire and evacuation levels", "Wildfire can threaten the Gorge, Mount Hood foothills and urban edges. Oregon uses three evacuation levels.",
      ["Know the levels: Level 1 BE READY (pay attention, prepare); Level 2 BE SET (be ready to leave at a moment's notice - go if you feel unsafe); Level 3 GO NOW (leave immediately).", "Keep a go-bag, fuel in the car and a plan for pets and people who need help leaving.", "Clear dry vegetation and debris near the house."],
      ["Follow official evacuation levels and routes; do not wait for a knock on the door at Level 3.", "Keep headlights on and windows closed when driving through smoke."],
      ["Return only when officials say it is safe; watch for hot spots, damaged power lines and unstable trees.", "Document damage with photos for insurance and assistance."],
      "https://www.publicalerts.org/evacuation", tags=["wildfire", "evacuation", "Level 3"])
guide("pr-smoke", "Wildfire smoke", "Smoke can travel hundreds of miles; fine particles harm lungs and hearts, especially for children, older adults and people with heart or lung disease.",
      ["Get a portable HEPA air cleaner or plan a 'clean room'; well-fitted N95 respirators help outdoors.", "Know how to set your air conditioning to recirculate."],
      ["Watch the Air Quality Index (Oregon's 'OregonAIR' app, Washington's air monitoring) and limit outdoor activity when it is unhealthy.", "Keep doors and windows closed, set A/C to recirculate and run a HEPA cleaner; go somewhere with clean air if it is hot and smoky."],
      ["Air out the house when the air quality improves; replace dirty filters."],
      "https://www.publicalerts.org/wildfire-smoke", tags=["smoke", "air quality", "AQI"])
guide("pr-flood", "Flooding and landslides", "Heavy autumn and winter rain can flood streams and streets and trigger landslides on steep slopes.",
      ["Check whether your home is in a flood or landslide hazard area (Oregon HazVu, FEMA flood map) while online.", "Keep storm drains clear of leaves; Gresham residents can use the seasonal sandbag station.", "If you live on or below a slope, watch for new cracks, tilting trees or sudden changes in water flow."],
      ["Never walk or drive through flood water - turn around. A few inches of moving water can knock you down and less than two feet can float a car.", "If you hear rumbling or see debris moving, move away from the path of the slide, uphill or across."],
      ["Stay away from flooded areas and slide zones; they can move again.", "Report flooding in Gresham streets: 503-618-2626 (business hours) or 503-661-3906 (after hours)."],
      "https://www.publicalerts.org/flooding-and-land-movement", tags=["flood", "landslide", "rain"])
guide("pr-winter", "Winter storms, snow and ice", "East winds from the Columbia River Gorge bring the region's worst ice storms; even a little ice can close roads and bring down trees and power lines.",
      ["Keep a supply of food, water, medicines and a way to stay warm without power for several days.", "Protect pipes: insulate exposed pipes and know how to shut off your water.", "Have sand or gravel, a shovel and traction cleats; avoid salt (it harms concrete, soil and streams)."],
      ["Stay home if roads are icy; if you must travel, check TripCheck and carry chains, blankets and water.", "Never use a generator, grill or camp stove indoors or in a garage - carbon monoxide kills.", "Keep away from downed lines and trees touching lines; report them to PGE at 1-800-542-8818 or 911 if dangerous."],
      ["Clear the sidewalk and street drains near your home; check on neighbours.", "If pipes froze, thaw them slowly and watch for leaks."],
      "https://www.publicalerts.org/winter-weather", extra_src="PublicAlerts.org; City of Gresham - Severe Weather", tags=["snow", "ice", "cold", "freezing"])
guide("pr-heat", "Extreme heat", "Heat is the deadliest weather hazard. It can be dangerous even below 90 F, especially after several hot days and warm nights - many local homes have no air conditioning.",
      ["Plan where you will go to cool off; find out how to get cooling-center information (211).", "Identify neighbours who live alone or without air conditioning."],
      ["Drink water, stay in the coolest room, use fans only when the air is cooler than about 90 F, and take cool showers.", "Never leave people or pets in parked cars.", "Signs of heat stroke (confusion, hot skin, fainting) are an emergency - call 911 and cool the person immediately."],
      ["Keep checking on vulnerable people - heat effects build up over multiple days."],
      "https://www.publicalerts.org/heat", tags=["heat", "cooling", "heat stroke"])
guide("pr-power", "Extended power outages", "Storms can cut power for days. Plan for light, heat, refrigeration, medical devices and communications.",
      ["Keep flashlights, batteries, a battery radio and power banks; plan for medical devices that need power.", "Know how to open your garage door manually."],
      ["Report the outage (PGE 503-464-7777). Keep fridge and freezer closed - food stays cold for hours.", "Use generators only outdoors, far from windows and doors. Carbon monoxide is invisible and odourless: if you feel dizzy or sick, get to fresh air and call 911 or Poison Control (1-800-222-1222).", "Unplug sensitive electronics to avoid surge damage when power returns."],
      ["Throw out refrigerated food that has been above 40 F for more than two hours.", "Reset clocks and check stored water and supplies."],
      "https://www.publicalerts.org/power-outage", tags=["power outage", "generator", "carbon monoxide"])
guide("pr-wind", "Severe wind storms", "Autumn and winter wind storms bring down trees and power lines across the region.",
      ["Trim dead branches near the house (property owners are responsible for street trees behind the curb in Gresham).", "Secure outdoor furniture and bins."],
      ["Stay indoors away from windows; avoid parking or walking under large trees.", "Treat every downed line as live."],
      ["Report trees on lines to PGE (1-800-542-8818) and trees blocking Gresham roads to 503-618-2626 or 503-661-3906 after hours."],
      "https://greshamoregon.gov/severe-weather", extra_src="City of Gresham - Severe Weather", tags=["wind", "trees", "power lines"])
guide("pr-volcano", "Volcanic hazards (Mount Hood, Mount St. Helens)", "The Portland area is within sight of active Cascade volcanoes. The most likely local effect of an eruption is ashfall; lahars (volcanic mudflows) mainly threaten river valleys draining the volcanoes.",
      ["Know whether you live, work or travel in a river valley below Mount Hood (Sandy, Hood, Zigzag rivers) or Mount St. Helens.", "Keep N95 masks, goggles and plastic sheeting with your supplies."],
      ["Follow USGS volcano alerts and official instructions; leave valley floors if told to.", "During ashfall stay indoors, close windows, wear an N95 mask and goggles outside, and avoid driving - ash is abrasive and slippery."],
      ["Clear ash from roofs carefully (it is heavy, especially when wet); keep ash out of drains and engines."],
      "https://www.usgs.gov/observatories/cvo", extra_src="USGS Cascades Volcano Observatory", tags=["volcano", "ash", "lahar"])
guide("pr-water", "Water supply interruptions and storage", "After an earthquake or major main break, tap water may be unavailable or unsafe for days to weeks.",
      ["Store at least 1 gallon per person (and per pet) per day for 14 days.", "Use food-grade containers or two-litre soda bottles; never milk jugs or chemical containers. Replace about every six months.", "Water from a treated city supply (like Gresham's) does not need bleach when stored; well water needs 1/8 teaspoon of bleach per gallon."],
      ["Follow your provider's boil-water or do-not-drink notices.", "Your water heater holds tens of gallons of usable water - learn how to drain it safely (turn off power or gas first)."],
      ["To disinfect clear water without boiling: 8 drops of unscented household bleach per gallon, mix and wait 30 minutes."],
      "https://www.greshamoregon.gov/emergency-preparedness/", extra_src="City of Gresham - Emergency Preparedness; PublicAlerts.org", essential=True, tags=["water", "storage", "bleach"])
guide("pr-toilet", "Emergency toilet (twin bucket)", "If sewers fail after an earthquake, you need a safe way to deal with human waste. In much of the Portland area (high water table) the Twin Bucket system is recommended.",
      ["Get two 5-gallon buckets with lids, a toilet seat or lid, plastic bags and sawdust, wood shavings or similar dry cover material.", "One bucket is for urine (pee), the other for solids (poo) covered with dry material."],
      ["Keep lids on; wash hands or use sanitiser every time.", "Do not flush toilets until you know the sewer lines are intact."],
      ["Follow official instructions for disposal; never dump waste into storm drains or streams."],
      "https://www.publicalerts.org/toilet", tags=["toilet", "sanitation", "earthquake"])
guide("pr-comms-plan", "Family communications plan", "Phones may be overloaded or down after a disaster. Agree a plan before you need it.",
      ["Choose an out-of-area contact everyone checks in with (long-distance calls and texts often get through when local ones do not).", "Pick two meeting places: near home, and outside the neighbourhood.", "Write key numbers on paper - phones die. Sign up for PublicAlerts and turn on emergency alerts on every phone."],
      ["Text instead of calling; keep calls short. Use social media check-in features if data works.", "Listen to NOAA Weather Radio or local radio for official information; PirateBox's chat and bulletin board work on its own Wi-Fi without internet."],
      ["Check in with your out-of-area contact; update your plan with what did not work."],
      "https://www.publicalerts.org/plans", tags=["family plan", "communications", "meeting place"])
guide("pr-animals", "Plan for pets and animals", "Include animals in every plan - many shelters only accept service animals, so plan alternatives.",
      ["Store at least two weeks of food, water and medicine for each animal; keep vaccination records and a recent photo.", "Use ID tags and microchips; have carriers and leashes ready."],
      ["Take pets with you when you evacuate - never leave them behind."],
      ["Animals may be stressed or disoriented; keep them leashed or contained. Lost pets: Multnomah County Animal Services 503-988-7387."],
      "https://www.publicalerts.org/animals", tags=["pets", "animals"])

# ---------------- Radio ----------------
RSRC = src("NOAA National Weather Service - NWR station data (weather.gov/nwr)", "https://www.weather.gov/nwr/stations?State=OR")
nwr = json.load(open(NWR))
for x in nwr:
    counties = sorted({f"{c['county']} {c['st']}" for c in x["counties"]})
    same = sorted({f"{c['county']} {c['st']}: {c['same']}" for c in x["counties"]})
    e = add("radio", "nwr-" + x["callsign"].lower(), f"NOAA Weather Radio {x['callsign']} - {x['sitename']} ({x['freq']} MHz)",
        f"Continuous NWS weather broadcasts and alerts from {x['siteloc']}. Covers: " + ", ".join(counties) + ".",
        radio={"service": "NOAA Weather Radio", "listen_mhz": float(x["freq"]), "mode": "FM (narrow)", "callsign": x["callsign"], "transmitter": x["siteloc"], "power_w": int(x["power"]) if str(x.get("power", "")).isdigit() else None, "receive_only": True},
        lat=float(x["lat"]), lon=float(x["lon"]), coord_source="NOAA NWR station data", area=", ".join(counties),
        details="Receive only - no licence needed to listen. SAME county codes for programming an alert radio: " + "; ".join(same) + ".",
        tags=["NOAA", "weather radio", "NWR", "SAME", x["callsign"]], essential=(x["callsign"] == "KIG98"), **RSRC)
add("radio", "rad-calling", "National simplex calling frequencies (amateur)", "Common places to call for contact without a repeater: 146.520 MHz FM (2 m) and 446.000 MHz FM (70 cm).",
    radio={"service": "Amateur radio", "listen_mhz": 146.52, "mode": "FM", "receive_only": False, "licence": "FCC amateur licence required to transmit"},
    area="United States", universal=True, details="Anyone may listen. Transmitting requires an FCC amateur licence. The Radio reference has band plans for every amateur band.",
    links=[{"label": "2 m band (Radio reference)", "url": "/utility/radio/#amateur-2m"}, {"label": "70 cm band (Radio reference)", "url": "/utility/radio/#amateur-70cm"}],
    **src("ARRL band plan (national calling frequencies)", "https://www.arrl.org/band-plan"), tags=["simplex", "146.52", "446.000", "calling"])
add("radio", "rad-net-nets", "Portland NET radio nets (weekly)", "NET amateur operators meet every Sunday: chat net 7:00 pm on K7LJ 443.300 MHz (+5 MHz, 100.0 Hz PL); training net 8:10 pm on the ARRG repeater 147.040 MHz (+600 kHz, 100.0 Hz PL).",
    radio={"service": "Amateur radio", "listen_mhz": 147.04, "offset": "+0.600", "tone": "100.0 Hz", "mode": "FM", "receive_only": False, "licence": "FCC amateur licence required to transmit"},
    area="Portland metro", details="Listening to a weekly net is a good way to check your radio reaches a repeater. Schedules can change.",
    **src("City of Portland - NET radio", "https://www.portland.gov/pbem/neighborhood-emergency-teams/crtradio"), tags=["NET", "net", "147.040", "ARES"])
add("radio", "rad-ares-mc", "Multnomah County ARES net (unconfirmed schedule)", "Reported Wednesday 7:00 pm net on 146.84 MHz (no tone), from a 2022 ARES newsletter.",
    radio={"service": "Amateur radio", "listen_mhz": 146.84, "offset": "-0.600", "tone": None, "mode": "FM", "receive_only": False, "licence": "FCC amateur licence required to transmit"},
    area="Multnomah County", confidence="low", details="Not confirmed by a current official schedule - listen before relying on it. ARES (Amateur Radio Emergency Service) is the ARRL's volunteer emergency communications program; RACES operates under government emergency management.",
    **src("Multnomah County ARES newsletter (2022), found by web search; original document not re-checked", ""), tags=["ARES", "RACES", "net", "146.84"])
add("radio", "rad-ccarc", "Clark County Amateur Radio Club (W7AIA) - EYEWARN net", "Weekly EYEWARN net reported Thursday 7:00 pm on the W7AIA 147.240 MHz repeater (2019 source).",
    radio={"service": "Amateur radio", "listen_mhz": 147.24, "offset": "+0.600", "tone": "94.8 Hz (per RepeaterBook; ORRC lists no tone)", "mode": "FM", "receive_only": False, "licence": "FCC amateur licence required to transmit"},
    area="Clark County, WA", confidence="low", details="Schedule and tone not confirmed by a current club source - listen first.",
    **src("ARRL club listing / SEA-PAC 2019 EYEWARN presentation", "https://www.arrl.org/Groups/view/clark-county-arc-wa"), tags=["Clark County", "EYEWARN", "ARES", "W7AIA"])
add("radio", "rad-personal", "FRS, GMRS, MURS and CB - licence-free and licensed personal radio", "FRS (22 channels), MURS (5 VHF channels) and CB need no licence; GMRS needs an FCC licence (no exam) and allows repeaters.",
    area="United States", universal=True,
    details="Common conventions: CB channel 9 (27.065 MHz) is for emergencies and channel 19 is the highway channel. Full channel tables are in the Radio reference. No GMRS repeaters are listed here yet - public GMRS repeater directories were not verified for this pack.",
    links=[{"label": "FRS", "url": "/utility/radio/#frs"}, {"label": "GMRS", "url": "/utility/radio/#gmrs"}, {"label": "MURS", "url": "/utility/radio/#murs"}, {"label": "CB", "url": "/utility/radio/#cb-radio"}],
    **src("PirateBox Radio reference (FCC rules summary)", "/utility/radio/"), tags=["FRS", "GMRS", "MURS", "CB", "walkie-talkie"], confidence="medium")
add("radio", "rad-marine", "Marine VHF on the Columbia and Willamette rivers", "Boaters: VHF channel 16 (156.800 MHz) is for distress, safety and calling; the U.S. Coast Guard monitors it.",
    radio={"service": "Marine VHF", "listen_mhz": 156.8, "mode": "FM", "receive_only": False, "licence": "Recreational boats in US waters may use a VHF without a station licence"},
    area="Columbia River, Willamette River", universal=True, confidence="medium",
    details="In a marine emergency call MAYDAY on channel 16 or call 911. Use working channels (e.g. 68, 69, 71, 72) for routine traffic. Full channel table in the Radio reference.",
    links=[{"label": "Marine VHF channels (Radio reference)", "url": "/utility/radio/#marine-vhf"}], **src("PirateBox Radio reference / USCG practice", "/utility/radio/#marine-vhf"), tags=["marine", "channel 16", "Coast Guard", "boat"])
add("radio", "rad-mesh", "Meshtastic and MeshCore in the region", "LoRa mesh texting on the US 902-928 MHz band without a licence. Listed local groups: PDXMesh (Portland & SW Washington) and MeshOregon.",
    radio={"service": "LoRa mesh (ISM band)", "mode": "LoRa", "receive_only": False, "licence": "Licence-free under FCC Part 15"},
    area="Portland & SW Washington", confidence="medium",
    details="The Meshtastic default public channel in the US is 'LongFast'. PirateBox's Mesh page shows public mesh traffic when a radio is connected. No regional MeshCore group was found in an official directory for this pack.",
    links=[{"label": "PirateBox Mesh", "url": "/mesh/"}, {"label": "Meshtastic local groups", "url": "https://meshtastic.org/docs/community/local-groups"}],
    **src("Meshtastic - Local groups", "https://meshtastic.org/docs/community/local-groups"), tags=["Meshtastic", "MeshCore", "LoRa", "mesh", "PDXMesh"])
add("radio", "rad-rules", "Who may transmit where", "Listening is legal on all of these frequencies; transmitting is not.",
    area="United States", universal=True, confidence="medium",
    details="Scanners, weather radios and SDRs are receive-only. Amateur (ham) frequencies and repeaters require an FCC amateur licence to transmit; GMRS requires an FCC GMRS licence; FRS, MURS and CB are licence-free within power and antenna limits; marine VHF is for boats. In a genuine emergency where life is at immediate risk and no other means is available, FCC rules allow any means of radio communication to summon help - that is not permission for routine use.",
    **src("FCC rules summary (47 CFR Parts 95 and 97)", "https://www.fcc.gov/wireless/bureau-divisions/mobility-division/general-mobile-radio-service-gmrs"), tags=["licence", "FCC", "legal"])

# Repeaters from ORRC published coordinations
rows = json.load(open(ORRC))
reg = {"portland metro", "nw oregon & sw washington", "sw washington", "portland"}
cities = {"gresham", "portland", "troutdale", "fairview", "boring", "sandy", "happy valley", "clackamas", "oregon city", "beaverton", "hillsboro", "vancouver", "vancouver wa", "camas", "washougal", "milwaukie", "lake oswego", "tigard", "west linn", "westlinn", "corbett", "damascus", "estacada", "wood village", "welches", "timberline", "government camp", "colton", "tualatin", "sherwood", "aloha", "scholls", "yacolt", "midway", "newberg"}
seen = set(); nrep = 0
for r in rows:
    tx, rx, city, call, holder, contact, sponsor, rnum, region, code = r[:10]
    f = float(tx)
    if not (144 <= f <= 148 or 420 <= f <= 450) or f == 426.25: continue
    if "unpublished" in region.lower(): continue
    if region.lower() not in reg and city.lower() not in cities: continue
    key = (tx, call, city.lower())
    if key in seen: continue
    seen.add(key)
    off = round(float(rx) - f, 4)
    m = re.search(r"(\d{2,3}\.\d)", code or ""); tone = (m.group(1) + " Hz") if m else None
    dcs = re.search(r"(D\d{3}|DCS ?\d{3})", code or "")
    if not tone and dcs: tone = "DCS " + re.sub(r"\D", "", dcs.group(1))
    mode = "D-STAR" if "dstar" in (code or "").lower() else "FM (assumed)"
    city_t = city.title().replace("Wa", "WA").replace("Westlinn", "West Linn")
    nrep += 1
    add("radio", f"rpt-{call.lower()}-{tx.replace('.', '')}-{len(seen)}", f"{call} {float(tx):.4f} MHz - {city_t}",
        f"Coordinated amateur repeater near {city_t}. Listen {float(tx):.4f} MHz, transmit {float(rx):.4f} MHz ({'+' if off > 0 else ''}{off:g} MHz)" + (f", tone {tone}" if tone else ", tone not listed") + ".",
        kind="repeater", radio={"service": "Amateur repeater", "listen_mhz": f, "transmit_mhz": float(rx), "offset": f"{'+' if off > 0 else ''}{off:g}", "tone": tone, "mode": mode,
        "callsign": call, "sponsor": sponsor or None, "nearest_city": city_t, "arrl_code": None if code in ("", "NULL") else code, "receive_only": False, "licence": "FCC amateur licence required to transmit"},
        area=f"{city_t} ({region.title()})", confidence="medium",
        details="Listed as a published ORRC coordination. A coordination means the frequency pair is assigned - it does not prove the repeater is on the air today, its coverage, or its current tone. 'ARRL code' is the published directory code (o = open, e = emergency power, l = linked; tone in brackets). Listen first.",
        tags=["repeater", "amateur", "ham", call, f"{float(tx):.3f}"], **src("Oregon Region Relay Council - Published Coordinations", "https://www.orrc.org/Coordinations/Published"))

GEO = json.load(open(sys.argv[4])) if len(sys.argv) > 4 else {}
for e in E:
    g = GEO.get(e["id"])
    if g and "lat" not in e:
        e["lat"], e["lon"] = round(g[0], 5), round(g[1], 5)
        e["coord_source"] = "OpenStreetMap Nominatim address match (approximate, (c) OpenStreetMap contributors, ODbL)"
pack = {
  "schema": "piratebox-local-pack", "schema_version": 2,
  "id": "us-or-portland-metro", "name": "Gresham, Portland metro & NW Oregon / SW Washington",
  "region_label": "Gresham · Portland metro · NW Oregon & SW Washington",
  "coverage": ["Gresham, Oregon", "East Multnomah County", "Multnomah County", "Portland metropolitan area", "Northwestern Oregon", "Southwestern Washington (Clark County)"],
  "timezone": "America/Los_Angeles", "verified": V, "version": 1,
  "map": {"center": {"lat": 45.50, "lon": -122.55}, "span_deg": 1.6, "note": "Public city-level view of the region - not the PirateBox's own location."},
  "notes": "Initial regional information pack researched 2026-12-06 from official city, county, state, federal, utility, hospital and radio-coordination sources. Directory information only: it does not say whether any place is open or operating during an emergency.",
  "licence": "Factual directory information compiled for PirateBox; summaries written for PirateBox, not copied publications. Coordinates (where marked) from OpenStreetMap Nominatim (c) OpenStreetMap contributors, ODbL, or from NOAA station data.",
  "categories": [
    {"id": "emergency", "title": "Emergency services", "summary": "911, non-emergency lines, emergency management, alerts, search and rescue, animals."},
    {"id": "medical", "title": "Medical", "summary": "Hospitals with emergency departments, crisis lines, poison control, public health."},
    {"id": "shelter", "title": "Shelters & assistance", "summary": "211, severe-weather shelters and cooling centers (when activated), food help."},
    {"id": "utilities", "title": "Utilities & outages", "summary": "Power, gas, water outages and how to report them; boil-water advisories."},
    {"id": "weather", "title": "Weather & hazards", "summary": "Weather service, volcano observatory and hazard maps."},
    {"id": "radio", "title": "Radio & communications", "summary": "NOAA Weather Radio, coordinated repeaters, nets, personal radio services, marine and mesh."},
    {"id": "transport", "title": "Transportation", "summary": "Transit, road conditions and winter road priorities."},
    {"id": "community", "title": "Community & government", "summary": "City halls, county information lines, libraries, geography."},
    {"id": "preparedness", "title": "Preparedness", "summary": "Before, during and after: earthquakes, wildfire, smoke, floods, winter storms, heat, outages, volcanoes, water."}
  ],
  "entries": E,
}
json.dump(pack, open(OUT, "w"), indent=1, ensure_ascii=False)
from collections import Counter
print("entries", len(E), Counter(e["category"] for e in E), "repeaters", nrep)
