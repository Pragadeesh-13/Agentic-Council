"""Realistic national policy benchmark cases for Agent + Moderator evaluation.

Unlike closed-world stipulated-fact tests, these proposals do NOT name specific states.
Each state must analyze the policy through its own real economic profile, articulate
concrete concerns and a clear stand, and the moderator must analyze all 8 declarations
deeply to select the 4 most affected states for debate and 3 for cross-examination.
"""
from typing import List, Dict, Any

POLICY_EVAL_CASES: List[Dict[str, Any]] = [
    {
        "id": "semiconductor-tariff-act",
        "title": "National Semiconductor Fabrication & Electronics Import Tariff Act",
        "policy": (
            "The Union Government proposes a 25% import tariff on printed circuit boards (PCBs), "
            "power semiconductors, and consumer electronics sub-assemblies for five years, paired with "
            "Rs 76,000 crore in capital subsidies and dedicated high-voltage industrial power corridors "
            "for domestic semiconductor fabs and electronics manufacturing clusters. Domestic OEMs must "
            "meet 40% local component sourcing within 36 months to remain eligible for public procurement."
        ),
        "states": [
            "Tamil Nadu", "Karnataka", "Maharashtra", "Gujarat",
            "Punjab", "Assam", "Kerala", "West Bengal",
        ],
        "panel_size": 4,
        "rebuttal_size": 3,
        "core_affected": ["Tamil Nadu", "Karnataka", "Maharashtra", "Gujarat"],
        "low_exposure": ["Punjab", "Assam"],
        "policy_terms": [
            "tariff", "25%", "semiconductor", "pcb", "circuit", "electronics",
            "76,000", "subsid", "fab", "40%", "local", "sourcing", "36 months",
            "power corridor", "procurement", "oem", "component", "import",
        ],
    },
    {
        "id": "e20-ethanol-mandate",
        "title": "National E20 Ethanol Blending & Feedstock Mandate",
        "policy": (
            "The Ministry of Petroleum mandates 20% ethanol blending (E20) in all retail petrol "
            "nationwide within 24 months. The bill introduces guaranteed federal distillery procurement "
            "prices for sugarcane molasses and surplus grain feedstock, offers interest subventions for "
            "new grain-based distilleries, and levies a Rs 2 per litre green compliance cess on legacy "
            "fossil-fuel refineries that miss quarterly blending targets."
        ),
        "states": [
            "Uttar Pradesh", "Maharashtra", "Punjab", "Gujarat",
            "Assam", "Tamil Nadu", "Delhi", "Kerala",
        ],
        "panel_size": 4,
        "rebuttal_size": 3,
        "core_affected": ["Uttar Pradesh", "Maharashtra", "Punjab", "Gujarat", "Assam"],
        "low_exposure": ["Delhi", "Kerala"],
        "policy_terms": [
            "ethanol", "e20", "20%", "blending", "petrol", "sugarcane", "molasses",
            "grain", "distiller", "refiner", "cess", "24 months", "feedstock",
            "procurement", "subvention", "fossil",
        ],
    },
    {
        "id": "digital-gig-labor-code",
        "title": "National Platform & Gig Worker Social Security Code",
        "policy": (
            "The Labour Ministry proposes a binding Gig Worker Social Security Code requiring all "
            "ride-hailing, quick-commerce delivery, and IT-enabled platform firms to contribute 4% of "
            "gross booking revenue into a portable federal healthcare and pension fund. The bill caps "
            "algorithmic work shifts at 10 hours per day, mandates quarterly wage-algorithm transparency "
            "audits, and bars unilateral account deactivation without a 7-day appeal window."
        ),
        "states": [
            "Karnataka", "Delhi", "Maharashtra", "Kerala",
            "Tamil Nadu", "Punjab", "Assam", "Gujarat",
        ],
        "panel_size": 4,
        "rebuttal_size": 3,
        "core_affected": ["Karnataka", "Delhi", "Maharashtra", "Kerala", "Tamil Nadu"],
        "low_exposure": ["Punjab", "Assam"],
        "policy_terms": [
            "gig", "platform", "4%", "booking", "social security", "healthcare",
            "pension", "algorithm", "10 hour", "shift", "wage", "audit",
            "deactivation", "7-day", "delivery", "ride-hailing", "portable",
        ],
    },
    {
        "id": "coal-carbon-cess-reform",
        "title": "Industrial Carbon Levy & Coal Cess Restructuring Bill",
        "policy": (
            "The Finance Ministry proposes doubling the clean-energy cess on thermal coal from Rs 400 "
            "to Rs 800 per tonne, introducing mandatory carbon-intensity ceilings for steel, cement, "
            "and petrochemical plants, and redirecting 70% of collected cess revenue into coastal "
            "solar-wind parks and green hydrogen export terminals, with 30% reserved for general "
            "federal grid upgrades."
        ),
        "states": [
            "Gujarat", "Tamil Nadu", "Maharashtra", "Assam",
            "West Bengal", "Punjab", "Delhi", "Kerala",
        ],
        "panel_size": 4,
        "rebuttal_size": 3,
        "core_affected": ["Gujarat", "Tamil Nadu", "Maharashtra", "Assam", "West Bengal"],
        "low_exposure": ["Delhi", "Kerala"],
        "policy_terms": [
            "coal", "carbon", "cess", "800", "400", "thermal", "steel", "cement",
            "petrochemical", "70%", "30%", "solar", "wind", "hydrogen", "coastal",
            "grid", "ceiling", "tonne",
        ],
    },
    {
        "id": "agri-msp-export-bill",
        "title": "Unified Crop MSP Guarantee & Agri-Export Quota Act",
        "policy": (
            "The Agriculture Ministry proposes a statutory Minimum Support Price (MSP) guarantee across "
            "23 notified crops funded 60% by the Union Government and 40% by state treasuries. "
            "Whenever retail food inflation exceeds 6%, automatic export quotas will restrict grain "
            "and sugar shipments. To finance rural cold-chain storage, the bill reallocates Rs 30,000 "
            "crore from metropolitan urban infrastructure grants."
        ),
        "states": [
            "Punjab", "Uttar Pradesh", "West Bengal", "Maharashtra",
            "Delhi", "Karnataka", "Gujarat", "Tamil Nadu",
        ],
        "panel_size": 4,
        "rebuttal_size": 3,
        "core_affected": ["Punjab", "Uttar Pradesh", "West Bengal", "Maharashtra", "Delhi"],
        "low_exposure": ["Karnataka", "Tamil Nadu"],
        "policy_terms": [
            "msp", "minimum support price", "23", "60%", "40%", "treasur",
            "export quota", "inflation", "6%", "30,000", "cold-chain",
            "urban", "infrastructure", "grain", "sugar", "procurement",
        ],
    },
]

# Sector keywords per state derived from app/personas/state_profiles.py
STATE_SECTOR_KEYWORDS: Dict[str, List[str]] = {
    "Tamil Nadu": ["manufactur", "electronic", "it ", "export", "industr", "autonom", "auto", "factory", "cluster", "coastal", "wind"],
    "Delhi": ["urban", "service", "education", "health", "metro", "capital", "commuter", "gig", "worker", "consumer", "municip"],
    "Punjab": ["agricult", "farm", "msp", "rural", "crop", "grain", "wheat", "paddy", "sugarcane", "mandi", "agrarian"],
    "Kerala": ["labor", "labour", "worker", "welfare", "health", "education", "remittance", "social", "union", "wage"],
    "Assam": ["oil", "refiner", "tea", "border", "infrastruct", "security", "northeast", "hill", "energy", "connectivity"],
    "Karnataka": ["it ", "tech", "startup", "bengaluru", "bangalore", "software", "platform", "agricult", "rural", "digital", "semiconductor"],
    "Maharashtra": ["finance", "gdp", "port", "manufactur", "mumbai", "sugar", "industr", "urban", "commerce", "export", "treasur"],
    "Uttar Pradesh": ["agricult", "sugarcane", "msme", "population", "infrastruct", "rural", "farmer", "distiller", "grain", "defense"],
    "West Bengal": ["agricult", "jute", "tea", "sme", "msme", "coal", "worker", "welfare", "federal", "treasur", "port", "steel"],
    "Gujarat": ["petrochemical", "textile", "port", "renewable", "solar", "wind", "refiner", "export", "hydrogen", "industr", "fab"],
}
