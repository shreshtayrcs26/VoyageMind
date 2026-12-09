import os
import re
import json
import traceback
import urllib.error
import urllib.parse
import urllib.request
from functools import wraps
from datetime import date, datetime, timedelta, timezone

import time


class _NoDriver(Exception):
    """Placeholder so the code still loads when one of the two database drivers is not installed."""


try:                                   # MySQL driver (used on your own PC)
    import mysql.connector
    from mysql.connector import Error as MySQLError, IntegrityError as MySQLIntegrityError
except ImportError:
    mysql, MySQLError, MySQLIntegrityError = None, _NoDriver, _NoDriver

try:                                   # PostgreSQL driver (used on Vercel with Neon/Supabase)
    import psycopg
    from psycopg.rows import dict_row
    PGError, PGIntegrityError = psycopg.Error, psycopg.IntegrityError
except ImportError:
    psycopg, dict_row, PGError, PGIntegrityError = None, None, _NoDriver, _NoDriver

Error = (MySQLError, PGError)                      # "any database error"
IntegrityError = (MySQLIntegrityError, PGIntegrityError)  # "duplicate / constraint error"
from dotenv import load_dotenv
from flask import Flask, jsonify, request, session, render_template, redirect, Response
from werkzeug.security import check_password_hash, generate_password_hash

# =========================================================
# CONFIGURATION
# =========================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(BASE_DIR, ".env")
# On your PC the values come from .env. On Vercel they come from Project > Settings > Environment Variables
# (override=False so real environment variables are never replaced by a stray .env file).
load_dotenv(dotenv_path=ENV_FILE, override=False)

MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost").strip()
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER = os.getenv("MYSQL_USER", "root").strip()
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "voyage_mind").strip()
# ONLINE (Vercel): add a free Postgres database from Vercel > Storage (Neon). Vercel then creates
# DATABASE_URL / POSTGRES_URL for you and the app switches to Postgres automatically.
# LOCAL (your PC): no DATABASE_URL -> the MySQL settings above are used.
DATABASE_URL = next((u for u in (os.getenv("DATABASE_URL", ""), os.getenv("POSTGRES_URL", ""),
                                 os.getenv("POSTGRES_PRISMA_URL", "")) if u.strip().startswith("postgres")), "").strip()
USE_PG = bool(DATABASE_URL)
# Cloud MySQL hosts (TiDB Cloud, Aiven, PlanetScale...) require an encrypted (TLS) connection.
# Set MYSQL_SSL=true in the environment for them. Leave it unset for local MySQL.
MYSQL_SSL = os.getenv("MYSQL_SSL", "false").strip().lower() in ("1", "true", "yes")

app = Flask(__name__, template_folder=os.path.join(BASE_DIR, "templates"),
            static_folder=os.path.join(BASE_DIR, "static"), static_url_path="/static")
app.secret_key = os.getenv("SECRET_KEY", "voyagemind-super-secret-key")
IS_PROD = os.getenv("FLASK_ENV", "development") == "production" or bool(os.getenv("VERCEL"))
app.config["SESSION_COOKIE_SECURE"] = IS_PROD
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["JSON_SORT_KEYS"] = False
if IS_PROD and app.secret_key == "voyagemind-super-secret-key":
    print("WARNING: SECRET_KEY is not set - set a long random value in your hosting environment variables.")


# =========================================================
# KARNATAKA 31 DISTRICTS WITH 10 PLACES EACH
# =========================================================

KARNATAKA_DATA = [
    {
        "name": "Bengaluru Urban",
        "places": ["Lalbagh Botanical Garden", "Bengaluru Palace", "Cubbon Park", "Vidhana Soudha", "Bannerghatta National Park", "ISKCON Temple Bengaluru", "Tipu Sultan's Summer Palace", "HAL Heritage Centre", "Ulsoor Lake", "Bull Temple"],
        "homestays": ["Garden City Homestay", "Urban Green Villa"]
    },
    {
        "name": "Bengaluru Rural",
        "places": ["Devanahalli Fort", "Ghati Subramanya Temple", "Shivagange Hill", "Makalidurga Fort", "Nandi Foothills", "Channarayana Durga", "Doddaballapura Handloom Center", "Avati Hill", "Nelamangala Heritage Walk", "Hesaraghatta Grasslands"],
        "homestays": ["Rural Vista Farmstay", "Foot-hills Retreat"]
    },
    {
        "name": "Ramanagara",
        "places": ["Ramadevara Betta (Sholay Rocks)", "Janapada Loka", "Mekanatu (Goat's Leap)", "Savandurga Monolith", "Channapatna Wooden Toy Village", "Sangama Confluence", "Arkavathi River Walk", "Kanakapura Adventure Camps", "Revana Siddeshwara Betta", "Manchinbele Dam"],
        "homestays": ["Silk Stone Stay", "Wild Valley Farmstay"]
    },
    {
        "name": "Mysuru",
        "places": ["Mysuru Palace", "Chamundi Hills", "Brindavan Gardens", "St. Philomena's Cathedral", "Mysuru Zoo", "Karanji Lake", "Jaganmohan Palace Gallery", "Railway Museum", "Ranganathittu Vicinity", "Lalitha Mahal Palace"],
        "homestays": ["Heritage Royal Homestay", "Chamundi Foothills Villa"]
    },
    {
        "name": "Kodagu (Coorg)",
        "places": ["Abbey Falls", "Raja's Seat", "Dubare Elephant Camp", "Talakaveri", "Nagarhole National Park", "Iruppu Falls", "Madikeri Fort", "Omkareshwara Temple", "Mandalpatti Peak", "Chelavara Falls"],
        "homestays": ["Coffee County Homestay", "Misty Woods Cottage"]
    },
    {
        "name": "Dakshina Kannada",
        "places": ["Panambur Beach", "Kudroli Gokarnath Temple", "Tannirbhavi Beach & Tree Park", "Mangaladevi Temple", "Pilikula Nisargadhama", "Kadri Manjunatha Temple", "Someshwara Beach", "Ullal Beach", "St. Aloysius Chapel", "Sultan Battery"],
        "homestays": ["Coastal Breeze Homestay", "Netravati River Retreat"]
    },
    {
        "name": "Udupi",
        "places": ["Sri Krishna Matha", "Malpe Beach", "St. Mary's Island", "Kaup Lighthouse Beach", "Maravanthe Beach", "Anegudde Vinayaka Temple", "Kodi Beach", "Barkur Heritage Complex", "Delta Beach (Hoode)", "Kudlu Theertha Falls"],
        "homestays": ["Palm Grove Homestay", "Temple Bell Villa"]
    },
    {
        "name": "Uttara Kannada",
        "places": ["Gokarna Om Beach", "Kudle Beach", "Yana Rocks & Caves", "Murudeshwar Temple & Beach", "Mirjan Fort", "Unchalli Falls", "Magod Falls", "Dandeli Wildlife & River Rafting", "Vibhuti Falls", "Karwar Rabindranath Tagore Beach"],
        "homestays": ["Devbagh Island Stay", "Dandeli Rainforest Camp"]
    },
    {
        "name": "Shivamogga",
        "places": ["Jog Falls", "Kodachadri Peak", "Sakrebailu Elephant Camp", "Agumbe Sunset Point", "Ikkeri Aghoreshwara Temple", "Keladi Heritage Museum", "Gajanur Dam", "Mandagadde Bird Sanctuary", "Kavaledurga Fort", "Barkana Falls"],
        "homestays": ["Areca County Homestay", "Western Ghats Abode"]
    },
    {
        "name": "Chikkamagaluru",
        "places": ["Mullayanagiri Peak", "Baba Budangiri", "Hebbe Falls", "Kemmangundi Hill Station", "Bhadra Wildlife Sanctuary", "Z Point", "Kalhatti Falls", "Kudremukh Peak", "Hirekolale Lake", "Belavadi Veera Narayana Temple"],
        "homestays": ["Cloud Mist Homestay", "Peak View Estate"]
    },
    {
        "name": "Hassan",
        "places": ["Belur Chennakeshava Temple", "Halebidu Hoysaleswara Temple", "Shravanabelagola Bahubali Monolith", "Shettihalli Rosary Church", "Gorur Hemavathi Dam", "Manjarabad Star Fort", "Bisle Ghat Viewpoint", "Jenukal Gudda", "Hasanamba Temple", "Mosale Twin Temples"],
        "homestays": ["Hoysala Heritage Stay", "Sakleshpur Plantations"]
    },
    {
        "name": "Belagavi",
        "places": ["Belagavi Fort", "Kamal Basti", "Gokak Falls", "Yellur Rajhansgad Fort", "Kittur Chennamma Fort", "Godchinamalaki Falls", "Military Mahadeva Temple", "Kapileshwar Temple", "Supa Dam", "Vajrapoha Falls"],
        "homestays": ["Kittur Valley Villa", "Belgaum Country Stay"]
    },
    {
        "name": "Dharwad",
        "places": ["Chandramouleshwara Temple", "Unkal Lake", "Nrupatunga Betta", "Sadhankeri Park", "Indira Gandhi Glass House", "Navalgund Rug Centers", "Kelgeri Lake", "Banashankari Temple Amargol", "Bendre Bhavan", "Karnataka University Botanical Garden"],
        "homestays": ["Vidyagiri Villa", "Dharwad Heritage House"]
    },
    {
        "name": "Vijayapura",
        "places": ["Gol Gumbaz", "Ibrahim Rauza", "Bara Kaman", "Jama Masjid", "Malik-e-Maidan Gun", "Gagan Mahal", "Upli Buruj", "Mehtar Mahal", "Asar Mahal", "Torvi Narasimha Temple"],
        "homestays": ["Adil Shahi Heritage Stay", "Bijapur Green Villa"]
    },
    {
        "name": "Ballari",
        "places": ["Ballari Fort (Rock Fort)", "Kumbara Gudda", "Sandur Kumaraswamy Temple", "Daroji Sloth Bear Sanctuary", "Narihalla Dam", "Toranagallu Lake", "Mincheri Hills", "Bellary Zoo", "Moka Weaving Village", "Donimalai Iron Ore Hills"],
        "homestays": ["Sandur Valley Homestay", "Bellary Rock Inn"]
    },
    {
        "name": "Vijayanagara",
        "places": ["Virupaksha Temple", "Vijaya Vittala Stone Chariot", "Lotus Mahal", "Elephant Stables", "Matanga Hill", "Queen's Bath", "Hampi Bazaar", "Tungabhadra Dam (TB Dam)", "Hazara Rama Temple", "Anegundi Historic Village"],
        "homestays": ["Hampi Heritage Farmstay", "River View Villa"]
    },
    {
        "name": "Bagalkote",
        "places": ["Badami Cave Temples", "Pattadakal UNESCO Monuments", "Aihole Durga Temple", "Banashankari Amma Temple", "Mahakuta Temple Group", "Agastya Lake", "Bhutanatha Temples", "Ilkal Saree Center", "Koodalasangama Confluence", "Mudhol Hound Kennels"],
        "homestays": ["Badami Rocks Homestay", "Chalukya Heritage Inn"]
    },
    {
        "name": "Bidar",
        "places": ["Bidar Fort", "Mahmud Gawan Madrasa", "Gurudwara Nanak Jhira Sahib", "Bahmani Tombs", "Chaukhandi of Hazrat Khalilullah", "Rangin Mahal", "Solah Khamba Mosque", "Barid Shahi Tombs", "Papnash Shiva Temple", "Kalyani Narasimha Jharna Cave Temple"],
        "homestays": ["Bidar Fort Haven", "Deccan Crown Stay"]
    },
    {
        "name": "Chamarajanagar",
        "places": ["Bandipur Tiger Reserve", "Biligirirangana Hills (BR Hills)", "Himavad Gopalaswamy Betta", "Male Mahadeshwara Hills (MM Hills)", "Bharachukki Falls", "Gaganachukki Falls", "Dzogchen Monastery", "Suvarnavathi Dam", "K Gudi Wilderness Camp", "Chamarajeshwara Temple"],
        "homestays": ["Bandipur Jungle Haven", "BR Hills Mist Retreat"]
    },
    {
        "name": "Chitradurga",
        "places": ["Chitradurga Fort (Elusuttina Kote)", "Chandravalli Caves", "Vani Vilasa Sagara Dam", "Jogimatti Hill Station", "Adumalleswara Temple", "Holalkere Ganapathi Temple", "Sirigere Matha Complex", "Hidimbeshwara Temple", "Gayathri Jalashaya", "Brahmagiri Archaeological Site"],
        "homestays": ["Fort View Cottage", "Windmill Plateau Stay"]
    },
    {
        "name": "Mandya",
        "places": ["Shivanasamudra Falls", "Ranganathittu Bird Sanctuary", "Krishna Raja Sagara Dam (KRS)", "Srirangapatna Fort & Ranganatha Swamy Temple", "Daria Daulat Bagh (Tipu Palace)", "Gumbaz", "Kokkare Bellur Pelican Sanctuary", "Melukote Cheluvanarayana Swamy Temple", "Brindavan Gardens", "Saumyakeshava Temple Nagamangala"],
        "homestays": ["Cauvery Bank Stay", "Sugar Country Homestay"]
    },
    {
        "name": "Kolar",
        "places": ["Kotilingeshwara Temple", "Kolar Gold Fields (KGF)", "Anthargange Caves & Trek", "Kurudumale Ganesha Temple", "Avani Sita Temple & Hills", "Someshwara Temple Kolar", "Chikka Tirupati", "Markandeya Dam", "Kolar Amma Temple", "Bethamangala Lake"],
        "homestays": ["Anthargange Base Cottage", "KGF Heritage Bungalow"]
    },
    {
        "name": "Tumakuru",
        "places": ["Devarayanadurga Hills & Temples", "Namada Chilume Spring", "Shivagange Water Trek", "Siddaganga Matha", "Pavagada Fort", "Goravanahalli Lakshmi Temple", "Madhugiri Monolith Fort", "Kaggaladu Bird Sanctuary", "Markonahalli Dam", "Channarayana Durga"],
        "homestays": ["Siddha Green Homestay", "Devarayanadurga View Stay"]
    },
    {
        "name": "Chikkaballapura",
        "places": ["Nandi Hills & Yoga Nandeeshwara", "Bhoganandeeshwara Temple", "Skandagiri (Night Trek)", "Sir M. Visvesvaraya Memorial Museum", "Muddenahalli", "Kaurava Kunda Peak", "Gudibande Fort", "Srinivasa Sagara Lake", "Ranganatha Swamy Temple Rangasthala", "Kaivara Thatayya Ashram"],
        "homestays": ["Nandi Foothills Farmstay", "Skandagiri Haven"]
    },
    {
        "name": "Davanagere",
        "places": ["Santhebennur Pushkarini (Tank)", "Kondajji Lake & Scout Camp", "Bathi Gudda", "Harihareshwara Temple Harihar", "Kunduvada Lake", "Ujjaini Saddharma Peetha", "Anagodu Nature Camp", "Shanti Sagara (Sulekere)", "Channagiri Fort", "Durgambika Temple"],
        "homestays": ["Butter City Villa", "Tungabhadra Breeze Farm"]
    },
    {
        "name": "Gadag",
        "places": ["Trikuteshwara Temple Complex", "Veeranarayana Temple", "Lakkundi Temples & Stepwells", "Magadi Bird Sanctuary", "Dambal Doddabasappa Temple", "Sudi Twin-Towered Temple", "Kotumachagi Stepwell", "Binkadakatti Zoo", "Gajendragad Fort", "Nargund Fort"],
        "homestays": ["Lakkundi Stone Cottage", "Heritage Gadag House"]
    },
    {
        "name": "Haveri",
        "places": ["Siddheshwara Temple", "Chaudayyadanapura Mukteshwara", "Ranebennur Blackbuck Sanctuary", "Utsav Rock Garden", "Kaginele Kanakadasa Palace", "Bankapura Peacock Sanctuary", "Galageshwara Temple", "Hole-Anveri Bird Sanctuary", "Tarakeshwara Temple Hangal", "Byadgi Chilli Market"],
        "homestays": ["Kaginele Heritage Stay", "Tungabhadra Retreat"]
    },
    {
        "name": "Kalaburagi",
        "places": ["Gulbarga Fort", "Khwaja Bande Nawaz Dargah", "Sharana Basaveshwara Temple", "Buddha Vihar", "Jevargi Jain Temples", "Sannati Ashokan Edicts", "Chincholi Wildlife Sanctuary", "Nagai Architectural Monuments", "Sedam Manikeshwari Temple", "Haft Gumbaz"],
        "homestays": ["Gulbarga Fort View", "Deccan Serene Homestay"]
    },
    {
        "name": "Koppal",
        "places": ["Mahadeva Temple Itagi", "Koppal Fort", "Kinnal Traditional Woodcrafts", "Kuknur Navalinga Temple", "Pampa Sarovar", "Anegundi Ranganatha Temple", "Huligi Huligemma Temple", "Tungabhadra Canals", "Munirabad Dam", "Hirebenakal Megalithic Site"],
        "homestays": ["Koppal Green Villa", "Pampa River View Retreat"]
    },
    {
        "name": "Raichur",
        "places": ["Raichur Fort", "Manoor Jurala Backwaters", "Tomb of Pir Sailani Shah", "Deosugur Sugureshwara Temple", "Bichal Raghavendra Swamy Mutt", "Kallur Mahalakshmi Temple", "Mudalagiriya Hill", "Anegundi Royal Enclosures", "Gabbur Temple Village", "Maski Inscription"],
        "homestays": ["Raichur Heritage Home", "Doab Valley Stay"]
    },
    {
        "name": "Yadgir",
        "places": ["Yadgir Fort (Nine Gates)", "Sleeping Buddha Hill (Shahapur)", "Gonal Somanatha Temple", "Doranahalli St. Anthony's Shrine", "Bheemarayanagudi Dam", "Mailapur Mailara Lingeshwara Temple", "Wankanadurg Fort", "Shorapur Fort & Palace", "Taylor's Manzil Shorapur", "Krishna-Bhima River Basin"],
        "homestays": ["Yadgir Country Villa", "Shahapur Hillside Stay"]
    }
]

# =========================================================
# STAYS & FOOD  (sample listings + approximate prices in INR)
# Prices are typical ranges for budgeting, NOT live rates.
# =========================================================

COASTAL = {"Dakshina Kannada", "Udupi", "Uttara Kannada"}
MALNAD = {"Kodagu (Coorg)", "Chikkamagaluru", "Shivamogga", "Hassan"}
SOUTH = {"Bengaluru Urban", "Bengaluru Rural", "Ramanagara", "Mysuru", "Chamarajanagar",
         "Chitradurga", "Mandya", "Kolar", "Tumakuru", "Chikkaballapura"}
PREMIUM = {"Bengaluru Urban", "Kodagu (Coorg)", "Uttara Kannada", "Chikkamagaluru"}
POPULAR = {"Mysuru", "Udupi", "Dakshina Kannada", "Vijayanagara", "Ramanagara", "Hassan",
           "Shivamogga", "Chamarajanagar", "Bengaluru Rural", "Chikkaballapura"}

FOOD_BY_REGION = {
    "coastal": [("Udupi-style vegetarian meals", 150), ("Fish thali & coastal seafood", 300),
                ("Neer dosa with chicken ghee roast", 250)],
    "malnad": [("Akki roti & kadubu with local curry", 180), ("Pandi / chicken curry with kadambuttu", 300),
               ("Filter coffee & plantation snacks", 80)],
    "south": [("Ragi mudde with saaru", 150), ("Masala dosa & filter coffee", 100),
              ("Bisi bele bath & traditional thali", 180)],
    "north": [("Jowar rotti with ennegayi", 160), ("Girmit & mirchi bajji", 90),
              ("Karnataka khanavali meals with kharada pudi", 200)],
}


def _round_to(value, step):
    return int(round(value / float(step))) * step


def enrich_districts(districts):
    """Turn homestay names into priced listings near specific places and add dining suggestions."""
    for d in districts:
        name, places = d["name"], d["places"]
        if name in PREMIUM:
            base, food_mult = 2600, 1.3
        elif name in POPULAR:
            base, food_mult = 1800, 1.1
        else:
            base, food_mult = 1200, 1.0
        region = ("coastal" if name in COASTAL else "malnad" if name in MALNAD
                  else "south" if name in SOUTH else "north")

        names = [h["name"] if isinstance(h, dict) else h for h in d["homestays"]]
        d["homestays"] = [
            {
                "name": names[0],
                "type": "Budget homestay",
                "price_per_night": base,
                "nearby_places": places[:5],
            },
            {
                "name": names[1],
                "type": "Premium stay",
                "price_per_night": _round_to(base * 1.7, 100),
                "nearby_places": places[5:],
            },
        ]
        d["restaurants"] = [
            {
                "dish": dish,
                "avg_cost_per_person": _round_to(cost * food_mult, 10),
                "near_place": places[(i * 3) % len(places)],
            }
            for i, (dish, cost) in enumerate(FOOD_BY_REGION[region])
        ]
    return districts


enrich_districts(KARNATAKA_DATA)

IST = timezone(timedelta(hours=5, minutes=30))


def today_india():
    """Today's date in India, so 'no past dates' is correct even on a UTC cloud server."""
    return datetime.now(IST).date()


# Support pan-India state expansion
STATE_DATABASE = [
    {
        "state": "Karnataka",
        "districts": KARNATAKA_DATA
    }
]


# =========================================================
# DATABASE CONNECTION & HELPERS
# =========================================================

def _pg_dsn():
    """Clean the connection string (drops provider-specific extras psycopg does not understand)."""
    parts = urllib.parse.urlsplit(DATABASE_URL)
    wanted = ("sslmode", "channel_binding", "connect_timeout")
    query = {k: v for k, v in urllib.parse.parse_qsl(parts.query) if k in wanted}
    query.setdefault("sslmode", "require")
    query.setdefault("connect_timeout", "10")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query), ""))


class PgCursor:
    """Makes a Postgres cursor behave like the MySQL one the rest of the code was written for."""

    def __init__(self, cur):
        self._cur = cur
        self.lastrowid = None

    def execute(self, sql, params=None):
        text = sql.strip()
        upper = text.upper()
        if "ON DUPLICATE KEY UPDATE ID=ID" in upper:           # MySQL style "ignore duplicate"
            text = text[:upper.index("ON DUPLICATE KEY")].rstrip() + " ON CONFLICT DO NOTHING"
        wants_id = upper.startswith("INSERT INTO USERS") and "RETURNING" not in upper
        if wants_id:
            text += " RETURNING id"
        self._cur.execute(text, params)
        if wants_id:
            row = self._cur.fetchone()
            self.lastrowid = row[0] if row else None
        return self

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    @property
    def rowcount(self):
        return self._cur.rowcount

    def close(self):
        self._cur.close()


class PgConnection:
    def __init__(self, raw):
        self._raw = raw

    def cursor(self, dictionary=False):
        return PgCursor(self._raw.cursor(row_factory=dict_row) if dictionary else self._raw.cursor())

    def commit(self):
        self._raw.commit()

    def rollback(self):
        self._raw.rollback()

    def close(self):
        self._raw.close()


def connect_db(database=None):
    """One place that opens the database: Postgres if DATABASE_URL exists, otherwise MySQL."""
    if USE_PG:
        if psycopg is None:
            raise PGError("psycopg is not installed - add 'psycopg[binary]' to requirements.txt")
        return PgConnection(psycopg.connect(_pg_dsn()))
    if mysql is None:
        raise MySQLError("mysql-connector-python is not installed")
    config = {
        "host": MYSQL_HOST,
        "port": MYSQL_PORT,
        "user": MYSQL_USER,
        "password": MYSQL_PASSWORD,
        "connection_timeout": 10,
    }
    if database:
        config["database"] = database
    if MYSQL_SSL:
        try:
            import certifi  # public CA bundle, works for TiDB Cloud / most cloud MySQL hosts
            config["ssl_ca"] = certifi.where()
        except ImportError:
            pass
        config["ssl_disabled"] = False
        config["ssl_verify_cert"] = True
    return mysql.connector.connect(**config)


SCHEMA_STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS users (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(100) NOT NULL,
        phone VARCHAR(20) NOT NULL UNIQUE,
        password_hash VARCHAR(255) NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS favorites (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        state_name VARCHAR(100) NOT NULL,
        district_name VARCHAR(100) NOT NULL,
        place_name VARCHAR(150) NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY unique_user_place (user_id, state_name, district_name, place_name),
        CONSTRAINT fk_favorites_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS travel_plans (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        state_name VARCHAR(100) NOT NULL,
        district_name VARCHAR(100) NOT NULL,
        place_name VARCHAR(150) NOT NULL,
        start_date DATE NOT NULL,
        end_date DATE NOT NULL,
        homestay_name VARCHAR(150) NOT NULL,
        homestay_area VARCHAR(200) NOT NULL,
        nightly_budget DECIMAL(10, 2) NOT NULL,
        total_trip_budget DECIMAL(12, 2) NOT NULL,
        estimated_stay_cost DECIMAL(12, 2) NOT NULL,
        notes TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT fk_plans_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    ) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS photo_cache (
        cache_key VARCHAR(255) PRIMARY KEY,
        url VARCHAR(1000) NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB""",
]


PG_SCHEMA_STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS users (
        id SERIAL PRIMARY KEY,
        name VARCHAR(100) NOT NULL,
        phone VARCHAR(20) NOT NULL UNIQUE,
        password_hash VARCHAR(255) NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS favorites (
        id SERIAL PRIMARY KEY,
        user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        state_name VARCHAR(100) NOT NULL,
        district_name VARCHAR(100) NOT NULL,
        place_name VARCHAR(150) NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (user_id, state_name, district_name, place_name)
    )""",
    """CREATE TABLE IF NOT EXISTS travel_plans (
        id SERIAL PRIMARY KEY,
        user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        state_name VARCHAR(100) NOT NULL,
        district_name VARCHAR(100) NOT NULL,
        place_name VARCHAR(150) NOT NULL,
        start_date DATE NOT NULL,
        end_date DATE NOT NULL,
        homestay_name VARCHAR(150) NOT NULL,
        homestay_area VARCHAR(200) NOT NULL,
        nightly_budget DECIMAL(10, 2) NOT NULL,
        total_trip_budget DECIMAL(12, 2) NOT NULL,
        estimated_stay_cost DECIMAL(12, 2) NOT NULL,
        notes TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS photo_cache (
        cache_key VARCHAR(255) PRIMARY KEY,
        url VARCHAR(1000) NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""",
]


def init_database():
    """Create the database (if allowed) and all tables (if missing). Safe to run every start."""
    if USE_PG:
        try:
            conn = connect_db()
            cur = conn.cursor()
            for statement in PG_SCHEMA_STATEMENTS:
                cur.execute(statement)
            conn.commit()
            cur.close()
            conn.close()
            print("Database ready (PostgreSQL)")
        except Error as e:
            print("DB INIT FAILED:", e)
        return

    try:
        conn = connect_db()
        cur = conn.cursor()
        cur.execute(
            f"CREATE DATABASE IF NOT EXISTS `{MYSQL_DATABASE}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
        conn.commit()
        cur.close()
        conn.close()
    except Error as e:
        # Cloud hosts often block CREATE DATABASE; the database already exists there.
        print("DB INIT (create database) skipped:", e)

    try:
        conn = connect_db(MYSQL_DATABASE)
        cur = conn.cursor()
        for statement in SCHEMA_STATEMENTS:
            cur.execute(statement)
        conn.commit()
        cur.close()
        conn.close()
        print("Database ready:", MYSQL_DATABASE)
    except Error as e:
        print("DB INIT FAILED:", e)


def handle_db_error(e):
    print("DB ERROR:", e)
    return jsonify({"success": False, "message": "Database error: " + str(e)}), 500


for _err_class in Error:
    if _err_class is not _NoDriver:
        app.register_error_handler(_err_class, handle_db_error)


def get_json_data():
    return request.get_json(silent=True) or {}


def normalize_phone(phone):
    digits = re.sub(r"\D", "", str(phone).strip())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) != 10 or digits[0] not in "6789":
        return ""
    return digits


def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify({"success": False, "message": "Please log in to continue."}), 401
        return function(*args, **kwargs)
    return wrapper


def get_user_by_id(user_id):
    connection = connect_db(MYSQL_DATABASE)
    cursor = connection.cursor(dictionary=True)
    cursor.execute("SELECT id, name, phone, created_at FROM users WHERE id = %s", (user_id,))
    user = cursor.fetchone()
    cursor.close()
    connection.close()
    if user and user.get("created_at"):
        user["created_at"] = user["created_at"].isoformat()
    return user


# =========================================================
# ROUTES
# =========================================================

@app.route("/")
def home():
    return render_template("index.html")


# =========================================================
# PLACE PHOTOS  (Wikipedia / Wikimedia lookup, cached)
# =========================================================

# Photo links are remembered in memory and in the photo_cache table, so they survive
# Vercel's serverless restarts (its disk is read-only, a JSON file cannot be used there).
PHOTO_CACHE = {}
PHOTO_FAILED = {}          # key -> time of a failed lookup; retried after 10 minutes
PHOTO_RETRY_SECONDS = 600


def cache_get(key):
    if key in PHOTO_CACHE:
        return PHOTO_CACHE[key]
    try:
        conn = connect_db(MYSQL_DATABASE)
        cur = conn.cursor()
        cur.execute("SELECT url FROM photo_cache WHERE cache_key = %s", (key[:255],))
        row = cur.fetchone()
        cur.close()
        conn.close()
        if row:
            PHOTO_CACHE[key] = row[0]
            return row[0]
    except Error:
        pass
    return None


def cache_set(key, url):
    if not url:
        PHOTO_FAILED[key] = time.time()   # remember the failure only briefly, it may work next time
        return
    PHOTO_FAILED.pop(key, None)
    PHOTO_CACHE[key] = url
    try:
        conn = connect_db(MYSQL_DATABASE)
        cur = conn.cursor()
        if USE_PG:
            cur.execute("INSERT INTO photo_cache (cache_key, url) VALUES (%s, %s) "
                        "ON CONFLICT (cache_key) DO UPDATE SET url = EXCLUDED.url", (key[:255], url[:1000]))
        else:
            cur.execute("REPLACE INTO photo_cache (cache_key, url) VALUES (%s, %s)", (key[:255], url[:1000]))
        conn.commit()
        cur.close()
        conn.close()
    except Error:
        pass


PLACEHOLDER_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500">'
    '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0" stop-color="#064e3b"/><stop offset="1" stop-color="#0b6b47"/></linearGradient></defs>'
    '<rect width="800" height="500" fill="url(#g)"/>'
    '<text x="400" y="260" font-family="Arial" font-size="34" fill="#ffffff" text-anchor="middle">{label}</text>'
    '</svg>'
)


BAD_IMAGE_WORDS = ("map", "locator", "logo", "flag", "emblem", "symbol", "seal", "coa_", "location")


def _good_image(url):
    low = (url or "").lower()
    if not low or low.split("?")[0].endswith((".svg", ".gif", ".tif", ".tiff", ".webm", ".ogv")):
        return False
    return not any(w in low.rsplit("/", 1)[-1] for w in BAD_IMAGE_WORDS)


def _get_json(base, params):
    req = urllib.request.Request(
        base + "?" + urllib.parse.urlencode(params),
        headers={"User-Agent": "VoyageMind/1.0 (student project)"},
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


def wikipedia_thumbnail(query):
    """Main image of the best-matching Wikipedia article."""
    data = _get_json("https://en.wikipedia.org/w/api.php", {
        "action": "query", "generator": "search", "gsrsearch": query, "gsrlimit": 5,
        "prop": "pageimages", "piprop": "thumbnail", "pithumbsize": 800,
        "format": "json", "origin": "*",
    })
    pages = sorted(data.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    for page in pages:
        thumb = page.get("thumbnail", {}).get("source")
        if _good_image(thumb):
            return thumb
    return None


def commons_thumbnail(query):
    """Photo search on Wikimedia Commons (many small temples/falls have photos only here)."""
    data = _get_json("https://commons.wikimedia.org/w/api.php", {
        "action": "query", "generator": "search", "gsrnamespace": 6, "gsrsearch": query,
        "gsrlimit": 6, "prop": "imageinfo", "iiprop": "url", "iiurlwidth": 800,
        "format": "json", "origin": "*",
    })
    pages = sorted(data.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    for page in pages:
        for info in page.get("imageinfo", []):
            thumb = info.get("thumburl") or info.get("url")
            if _good_image(thumb):
                return thumb
    return None


def find_photo(place, district):
    short = re.sub(r"\(.*?\)", "", place).strip()
    attempts = (
        (wikipedia_thumbnail, f"{short} {district} Karnataka"),
        (commons_thumbnail, f"{short} {district}"),
        (wikipedia_thumbnail, f"{short} Karnataka"),
        (commons_thumbnail, f"{short} Karnataka"),
        (wikipedia_thumbnail, short),
        (commons_thumbnail, short),
        (wikipedia_thumbnail, f"{district} district Karnataka"),
    )
    for func, query in attempts:
        try:
            url = func(query)
        except Exception:
            url = None
        if url:
            return url
    return None


@app.route("/api/place-photo")
def place_photo():
    place = request.args.get("place", "").strip()
    district = request.args.get("district", "").strip()
    if not place:
        return Response(PLACEHOLDER_SVG.format(label="VoyageMind"), mimetype="image/svg+xml")

    key = f"{place}|{district}"
    url = cache_get(key)
    if url is None:
        failed_at = PHOTO_FAILED.get(key)
        if failed_at and time.time() - failed_at < PHOTO_RETRY_SECONDS:
            url = ""                       # failed very recently: do not hammer Wikipedia again
        else:
            url = find_photo(place, district)
            cache_set(key, url)

    if url:
        resp = redirect(url, code=302)
        # s-maxage lets Vercel's CDN keep the redirect too, so each photo is looked up only once
        resp.headers["Cache-Control"] = "public, max-age=86400, s-maxage=604800"
        return resp
    label = place if len(place) < 28 else place[:26] + "..."
    resp = Response(PLACEHOLDER_SVG.format(label=label.replace("&", "and")), mimetype="image/svg+xml")
    resp.headers["Cache-Control"] = "no-store"   # never let a browser/CDN keep the placeholder
    return resp


# =========================================================
# GEMINI AI  (Google Gemini API - key in GEMINI_API_KEY)
#   1) /api/ai-itinerary  -> day-by-day trip plan for the Plan a Trip page
#   2) /api/ai-chat       -> "Ask VoyageMind AI" travel assistant (chat bubble)
# =========================================================

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
# gemini-2.0-flash was shut down by Google on 1 June 2026, so do NOT use it.
# The first model that works is used; set GEMINI_MODEL to force a specific one.
GEMINI_MODELS = [m for m in (
    os.getenv("GEMINI_MODEL", "").strip(), "gemini-3.8-flash", "gemini-3.6-flash",
    "gemini-2.5-flash-lite", "gemini-3.1-flash-lite",
) if m]

AI_COOLDOWN_SECONDS = 3
_last_ai_call = {}  # user_id -> time of last AI request (simple abuse protection)

TRAVEL_SYSTEM_PROMPT = (
    "You are VoyageMind AI, a friendly and practical travel guide for Karnataka, India. "
    "Only help with Karnataka travel: places, routes, food, stays, budgets, weather, festivals, safety and packing. "
    "If asked about something unrelated, politely say you only help with Karnataka trips. "
    "Prices are approximate and in Indian rupees. Never invent exact bus/train timings or phone numbers - "
    "suggest checking KSRTC, IRCTC or Google Maps for those. "
    "Use plain text only: no markdown symbols such as ** or #. Be concise and clear."
)


class GeminiError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.message = message
        self.status = status


def call_gemini(contents, system=None, max_tokens=1500):
    """contents = [{"role": "user"|"model", "parts": [{"text": ...}]}]. Returns the reply text."""
    if not GEMINI_API_KEY:
        raise GeminiError("AI is not configured (GEMINI_API_KEY is missing).", 503)

    payload = {"contents": contents, "generationConfig": {"temperature": 0.7, "maxOutputTokens": max_tokens}}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    body = json.dumps(payload).encode("utf-8")

    last_error = GeminiError("AI service is unavailable right now. Try again.")
    for model in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        req = urllib.request.Request(
            url, data=body,
            headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI_API_KEY},
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            candidate = (data.get("candidates") or [{}])[0]
            parts = candidate.get("content", {}).get("parts", [])
            text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
            if text:
                return text
            last_error = GeminiError("The AI returned an empty answer. Please try again.")
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8")[:300]
            except Exception:
                pass
            print(f"GEMINI ERROR model={model} status={e.code}: {detail}")
            if e.code in (400, 401, 403) and "API key" in detail:
                raise GeminiError("The Gemini API key is invalid or not allowed. Check GEMINI_API_KEY.", 503)
            if e.code == 429:
                last_error = GeminiError("AI limit reached for now (free quota). Please try again in a minute.", 429)
            else:
                last_error = GeminiError("AI service is unavailable right now. Try again.")
            # 404 / 429 / 5xx -> try the next model in the list
        except Exception as e:  # timeouts, network errors
            print(f"GEMINI ERROR model={model}: {e}")
            last_error = GeminiError("AI service timed out. Please try again.")
    raise last_error


def ai_guard():
    """Returns an error response if the user is calling the AI too fast, else None."""
    now = time.time()
    uid = session.get("user_id")
    if now - _last_ai_call.get(uid, 0) < AI_COOLDOWN_SECONDS:
        return jsonify({"success": False, "message": "Please wait a few seconds between AI requests."}), 429
    _last_ai_call[uid] = now
    if len(_last_ai_call) > 5000:
        _last_ai_call.clear()
    return None


def find_district(name):
    for d in KARNATAKA_DATA:
        if d["name"].lower() == str(name).strip().lower():
            return d
    return None


@app.route("/api/ai-itinerary", methods=["POST"])
@login_required
def ai_itinerary():
    data = get_json_data()
    district_name = str(data.get("district", "")).strip()[:100]
    place = str(data.get("place", "")).strip()[:150]
    homestay = str(data.get("homestay", "")).strip()[:150]
    start = str(data.get("start_date", "")).strip()
    end = str(data.get("end_date", "")).strip()
    budget = str(data.get("total_budget", "")).strip()[:20]
    nightly = str(data.get("nightly_budget", "")).strip()[:20]
    travelers = str(data.get("travelers", "")).strip()[:30]
    style = str(data.get("style", "")).strip()[:30]
    interests = str(data.get("interests", "")).strip()[:200]

    if not district_name or not place:
        return jsonify({"success": False, "message": "District and place are required."}), 400
    district = find_district(district_name)
    if not district:
        return jsonify({"success": False, "message": "Unknown district."}), 400
    if not GEMINI_API_KEY:
        return jsonify({"success": False, "message": "AI is not configured (missing GEMINI_API_KEY)."}), 503
    blocked = ai_guard()
    if blocked:
        return blocked

    days_text, nights, days = "", 0, 0
    try:
        nights = (date.fromisoformat(end) - date.fromisoformat(start)).days
        days = nights + 1
        if 1 <= days <= 14:
            days_text = f"for {days} days ({start} to {end})"
    except ValueError:
        pass

    # Give Gemini the real data from this project so the plan stays accurate and consistent.
    other_places = ", ".join(p for p in district["places"] if p != place)
    food = "; ".join(f"{r['dish']} (about INR {r['avg_cost_per_person']} per person)" for r in district["restaurants"])
    budget_line = f"Total trip budget: INR {budget or 'flexible'}."
    try:
        if nightly and nights > 0:
            stay_cost = float(nightly) * nights
            budget_line += f" Stay costs about INR {stay_cost:,.0f} ({nights} nights at INR {nightly}), so split the rest across food, local travel and entry fees."
        elif nightly:
            budget_line += f" Stay is about INR {nightly} per night."
    except ValueError:
        pass

    prompt = (
        f"Create a practical itinerary {days_text} for visiting {place} in {district['name']} district, Karnataka, India.\n"
        f"Stay: {homestay or 'not decided'}.\n{budget_line}\n"
        f"Travellers: {travelers or 'not specified'}. Pace/style: {style or 'balanced'}. "
        f"Interests: {interests or 'general sightseeing'}.\n"
        f"Other attractions in this district you may include: {other_places}.\n"
        f"Local food to suggest: {food}.\n"
        "Format: for each day write 'Day N' then Morning, Afternoon and Evening lines (one or two short sentences each). "
        "End with 'Budget split:' (food, local travel, entry fees, in INR) and 'Tips:' (2 or 3 short tips). "
        "Plain text only, no markdown symbols, under 350 words."
    )
    try:
        text = call_gemini([{"role": "user", "parts": [{"text": prompt}]}], system=TRAVEL_SYSTEM_PROMPT, max_tokens=1800)
        return jsonify({"success": True, "itinerary": text})
    except GeminiError as e:
        return jsonify({"success": False, "message": e.message}), e.status


@app.route("/api/ai-chat", methods=["POST"])
@login_required
def ai_chat():
    data = get_json_data()
    message = str(data.get("message", "")).strip()[:600]
    history = data.get("history", [])
    if not message:
        return jsonify({"success": False, "message": "Type a question first."}), 400
    blocked = ai_guard()
    if blocked:
        return blocked

    contents = []
    if isinstance(history, list):
        for item in history[-8:]:  # keep only the last few turns
            if not isinstance(item, dict):
                continue
            role = "model" if item.get("role") == "model" else "user"
            text = str(item.get("text", "")).strip()[:1200]
            if text:
                contents.append({"role": role, "parts": [{"text": text}]})
    contents.append({"role": "user", "parts": [{"text": message}]})
    # Gemini needs the first message to be from the user and roles to alternate
    while contents and contents[0]["role"] != "user":
        contents.pop(0)

    try:
        reply = call_gemini(contents, system=TRAVEL_SYSTEM_PROMPT, max_tokens=900)
        return jsonify({"success": True, "reply": reply})
    except GeminiError as e:
        return jsonify({"success": False, "message": e.message}), e.status


_last_diag = [0.0]


def gemini_diagnose():
    """Tries every model with a tiny prompt and reports what Google answered (the key is never shown)."""
    if not GEMINI_API_KEY:
        return [{"problem": "GEMINI_API_KEY is empty in this deployment"}]
    results = []
    body = json.dumps({"contents": [{"role": "user", "parts": [{"text": "Reply with the word OK"}]}]}).encode("utf-8")
    for model in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json",
                                                             "x-goog-api-key": GEMINI_API_KEY})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                results.append({"model": model, "status": resp.status, "result": "WORKS"})
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8")[:350].replace(GEMINI_API_KEY, "***")
            except Exception:
                pass
            results.append({"model": model, "status": e.code, "google_said": detail})
        except Exception as e:
            results.append({"model": model, "error": str(e)[:200]})
    return results


@app.route("/api/health")
def health():
    """Open /api/health on your live site to check the database and AI setup (no secrets are shown)."""
    db_ok, db_error = True, ""
    try:
        conn = connect_db(MYSQL_DATABASE)
        conn.close()
    except Error as e:
        db_ok, db_error = False, str(e)[:200]
    ai_test = None
    if request.args.get("ai") == "1":      # open /api/health?ai=1 to test Gemini
        if time.time() - _last_diag[0] < 10:
            ai_test = "please wait 10 seconds and refresh"
        else:
            _last_diag[0] = time.time()
            ai_test = gemini_diagnose()
    return jsonify({
        "ai_test": ai_test,
        "database": "connected" if db_ok else "FAILED: " + db_error,
        "engine": "postgresql" if USE_PG else "mysql",
        "db_host": (urllib.parse.urlsplit(DATABASE_URL).hostname if USE_PG else MYSQL_HOST),
        "ai_key_set": bool(GEMINI_API_KEY),
        "ai_models": GEMINI_MODELS,
        "production": IS_PROD,
    }), (200 if db_ok else 503)


@app.route("/api/destinations", methods=["GET"])
@login_required
def get_destinations():
    return jsonify({"success": True, "data": STATE_DATABASE})


@app.route("/api/register", methods=["POST"])
def register():
    data = get_json_data()
    name = data.get("name", "").strip()
    phone = normalize_phone(data.get("phone"))
    password = data.get("password", "")
    confirm_password = data.get("confirm_password", "")

    if not name or not phone:
        return jsonify({"success": False, "message": "Valid name and 10-digit mobile number required."}), 400
    if len(password) < 8 or password != confirm_password:
        return jsonify({"success": False, "message": "Passwords must match and have at least 8 characters."}), 400

    try:
        connection = connect_db(MYSQL_DATABASE)
        cursor = connection.cursor()
        hashed = generate_password_hash(password)
        cursor.execute("INSERT INTO users (name, phone, password_hash) VALUES (%s, %s, %s)", (name, phone, hashed))
        connection.commit()
        user_id = cursor.lastrowid
        cursor.close()
        connection.close()

        session.clear()
        session["user_id"] = user_id
        return jsonify({"success": True, "message": "Account created successfully.", "user": get_user_by_id(user_id)}), 201
    except IntegrityError:
        return jsonify({"success": False, "message": "This phone number is already registered."}), 409
    except Error as e:
        print("DB ERROR (register):", e)
        return jsonify({"success": False, "message": "Database error: " + str(e)}), 500


@app.route("/api/login", methods=["POST"])
def login():
    data = get_json_data()
    phone = normalize_phone(data.get("phone"))
    password = data.get("password", "")

    if not phone or not password:
        return jsonify({"success": False, "message": "Provide valid phone and password."}), 400

    try:
        connection = connect_db(MYSQL_DATABASE)
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT id, password_hash FROM users WHERE phone = %s", (phone,))
        user = cursor.fetchone()
        cursor.close()
        connection.close()
    except Error as e:
        print("DB ERROR (login):", e)
        return jsonify({"success": False, "message": "Database error: " + str(e)}), 500

    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"success": False, "message": "Incorrect phone number or password."}), 401

    session.clear()
    session["user_id"] = user["id"]
    return jsonify({"success": True, "message": "Login successful.", "user": get_user_by_id(user["id"])})


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"success": True, "message": "Logged out successfully."})


@app.route("/api/me", methods=["GET"])
def get_profile():
    if not session.get("user_id"):
        return jsonify({"success": False, "user": None})
    user = get_user_by_id(session["user_id"])
    return jsonify({"success": True, "user": user})


@app.route("/api/profile/update", methods=["POST"])
@login_required
def update_profile():
    data = get_json_data()
    name = data.get("name", "").strip()
    phone = normalize_phone(data.get("phone"))
    old_password = data.get("old_password", "")
    new_password = data.get("new_password", "")

    if not name or not phone:
        return jsonify({"success": False, "message": "Name and valid mobile number are required."}), 400

    user_id = session["user_id"]
    connection = connect_db(MYSQL_DATABASE)
    cursor = connection.cursor(dictionary=True)
    cursor.execute("SELECT password_hash FROM users WHERE id = %s", (user_id,))
    user = cursor.fetchone()

    if new_password:
        if not old_password or not check_password_hash(user["password_hash"], old_password):
            cursor.close()
            connection.close()
            return jsonify({"success": False, "message": "Current password verification failed."}), 400
        if len(new_password) < 8:
            cursor.close()
            connection.close()
            return jsonify({"success": False, "message": "New password must be at least 8 characters."}), 400
        password_hash = generate_password_hash(new_password)
    else:
        password_hash = user["password_hash"]

    try:
        cursor.execute("UPDATE users SET name = %s, phone = %s, password_hash = %s WHERE id = %s", (name, phone, password_hash, user_id))
        connection.commit()
        cursor.close()
        connection.close()
        return jsonify({"success": True, "message": "Profile updated successfully.", "user": get_user_by_id(user_id)})
    except IntegrityError:
        cursor.close()
        connection.close()
        return jsonify({"success": False, "message": "That phone number is already registered by another user."}), 409


@app.route("/api/favorites", methods=["GET"])
@login_required
def get_favorites():
    connection = connect_db(MYSQL_DATABASE)
    cursor = connection.cursor(dictionary=True)
    cursor.execute("SELECT id, state_name, district_name, place_name, created_at FROM favorites WHERE user_id = %s ORDER BY created_at DESC", (session["user_id"],))
    favs = cursor.fetchall()
    cursor.close()
    connection.close()
    return jsonify({"success": True, "favorites": favs})


@app.route("/api/favorites", methods=["POST"])
@login_required
def add_favorite():
    data = get_json_data()
    state = data.get("state_name", "Karnataka").strip()
    district = data.get("district_name", "").strip()
    place = data.get("place_name", "").strip()

    if not district or not place:
        return jsonify({"success": False, "message": "District and place are required."}), 400

    try:
        connection = connect_db(MYSQL_DATABASE)
        cursor = connection.cursor()
        cursor.execute("""
            INSERT INTO favorites (user_id, state_name, district_name, place_name)
            VALUES (%s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE id=id
        """, (session["user_id"], state, district, place))
        connection.commit()
        cursor.close()
        connection.close()
        return jsonify({"success": True, "message": f"{place} saved to favorites."})
    except Error as e:
        print("DB ERROR (favorite):", e)
        return jsonify({"success": False, "message": "Could not save favorite."}), 500


@app.route("/api/favorites", methods=["DELETE"])
@login_required
def remove_favorite():
    data = get_json_data()
    place = data.get("place_name", "").strip()

    connection = connect_db(MYSQL_DATABASE)
    cursor = connection.cursor()
    cursor.execute("DELETE FROM favorites WHERE user_id = %s AND place_name = %s", (session["user_id"], place))
    connection.commit()
    cursor.close()
    connection.close()
    return jsonify({"success": True, "message": "Favorite removed."})


@app.route("/api/plans", methods=["GET"])
@login_required
def get_trip_plans():
    connection = connect_db(MYSQL_DATABASE)
    cursor = connection.cursor(dictionary=True)
    cursor.execute("""
        SELECT id, state_name, district_name, place_name, start_date, end_date,
               homestay_name, homestay_area, nightly_budget, total_trip_budget,
               estimated_stay_cost, notes, created_at
        FROM travel_plans WHERE user_id = %s ORDER BY start_date DESC
    """, (session["user_id"],))
    plans = cursor.fetchall()
    cursor.close()
    connection.close()

    for p in plans:
        for f in ("start_date", "end_date", "created_at"):
            if p.get(f):
                p[f] = p[f].isoformat()
        for f in ("nightly_budget", "total_trip_budget", "estimated_stay_cost"):
            if p.get(f) is not None:
                p[f] = float(p[f])
    return jsonify({"success": True, "plans": plans})


@app.route("/api/plans", methods=["POST"])
@login_required
def create_trip_plan():
    data = get_json_data()
    state = data.get("state_name", "Karnataka").strip()
    district = data.get("district_name", "").strip()
    place = data.get("place_name", "").strip()
    start_date_str = data.get("start_date", "").strip()
    end_date_str = data.get("end_date", "").strip()
    homestay_name = data.get("homestay_name", "").strip()
    homestay_area = data.get("homestay_area", "").strip()
    notes = data.get("notes", "").strip()

    if not all([state, district, place, start_date_str, end_date_str, homestay_name, homestay_area]):
        return jsonify({"success": False, "message": "All fields are required."}), 400

    try:
        start = date.fromisoformat(start_date_str)
        end = date.fromisoformat(end_date_str)
        nightly_budget = float(data.get("nightly_budget"))
        total_trip_budget = float(data.get("total_trip_budget"))
    except (ValueError, TypeError):
        return jsonify({"success": False, "message": "Invalid dates or budget numbers."}), 400

    if start < today_india():
        return jsonify({"success": False, "message": "Check-in date cannot be in the past."}), 400
    if end <= start:
        return jsonify({"success": False, "message": "Check-out date must be after check-in date."}), 400

    if nightly_budget < 0 or total_trip_budget < 0:
        return jsonify({"success": False, "message": "Budget cannot be negative."}), 400
    notes = notes[:8000]

    nights = (end - start).days
    estimated_stay_cost = round(nightly_budget * nights, 2)

    connection = connect_db(MYSQL_DATABASE)
    cursor = connection.cursor()
    cursor.execute("""
        INSERT INTO travel_plans (
            user_id, state_name, district_name, place_name,
            start_date, end_date, homestay_name, homestay_area,
            nightly_budget, total_trip_budget, estimated_stay_cost, notes
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (
        session["user_id"], state, district, place,
        start_date_str, end_date_str, homestay_name, homestay_area,
        nightly_budget, total_trip_budget, estimated_stay_cost, notes or None
    ))
    connection.commit()
    cursor.close()
    connection.close()

    return jsonify({"success": True, "message": "Trip plan saved successfully!"}), 201


@app.route("/api/plans/<int:plan_id>", methods=["DELETE"])
@login_required
def delete_trip_plan(plan_id):
    connection = connect_db(MYSQL_DATABASE)
    cursor = connection.cursor()
    cursor.execute("DELETE FROM travel_plans WHERE id = %s AND user_id = %s", (plan_id, session["user_id"]))
    connection.commit()
    deleted = cursor.rowcount
    cursor.close()
    connection.close()
    if not deleted:
        return jsonify({"success": False, "message": "Trip plan not found."}), 404
    return jsonify({"success": True, "message": "Trip plan deleted."})


init_database()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=not IS_PROD)