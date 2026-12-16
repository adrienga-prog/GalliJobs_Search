"""Prototype historique (avant JobAggregator) — conservé comme référence.

Ce script a servi à valider JobSpy et un scoring "maison" dans un seul fichier.
La version propre du projet vit dans JobAggregator/ (collector.py, dedup.py,
filters.py, scoring.py).

Il n'est plus exécuté par le pipeline : ne pas modifier.
"""


from jobspy import scrape_jobs

POSITIVE_TITLE = {
    "3d artist": 50,
    "environment artist": 50,
    "character artist": 50,
    "prop artist": 45,
    "technical artist": 45,
    "game artist": 45,
    "cg artist": 45,
    "infographiste 3d": 40,
    "artiste 3d": 40,
    "archviz": 40,
    "cgi": 35,
}

POSITIVE_DESC = {
    "3ds max": 15,
    "blender": 15,
    "maya": 15,
    "zbrush": 15,
    "substance painter": 15,
    "substance designer": 15,
    "unreal engine": 15,
    "unreal": 15,
    "unity": 10,
    "v-ray": 15,
    "vray": 15,
    "corona": 15,
    "twinmotion": 15,
    "lumion": 10,
    "vfx": 10,
    "animation": 8,
}

NEGATIVE = {
    "bim": -100,
    "revit": -80,
    "projeteur": -60,
    "génie civil": -100,
    "genie civil": -100,
    "autocad": -50,
    "cvc": -70,
    "nucléaire": -80,
    "nucleaire": -80,
    "tuyauterie": -80,
}

def score_job(row):

    score = 0

    title = str(row.get("title", "")).lower()
    desc = str(row.get("description", "")).lower()

    for keyword, points in POSITIVE_TITLE.items():
        if keyword in title:
            score += points

    for keyword, points in POSITIVE_DESC.items():
        if keyword in desc:
            score += points

    full_text = title + " " + desc

    for keyword, penalty in NEGATIVE.items():
        if keyword in full_text:
            score += penalty

    return score


jobs = scrape_jobs(
    site_name=[
        "linkedin",
        "indeed",
        "glassdoor"
    ],
    search_term="3D Artist",
    location="France",
    results_wanted=100,
    hours_old=168,
    country_indeed="France"
)

jobs["score"] = jobs.apply(score_job, axis=1)

jobs = jobs.sort_values(
    by="score",
    ascending=False
)

jobs = jobs[jobs["score"] >= 20]

print(jobs[[
    "score",
    "site",
    "title",
    "company"
]].to_string())

jobs.to_csv(
    "jobs_filtered.csv",
    index=False
)

print("\nExport terminé")