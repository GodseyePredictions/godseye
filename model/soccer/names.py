"""Club name matching across sources. ESPN, Understat, football-data.co.uk and ClubElo each spell clubs their own way
("Manchester United", "Man United", "Man Utd"). The club_aliases table holds hand-checked mappings and always wins;
otherwise names are compared after `norm`. Anything that still does not match is reported, never guessed.
"""
import re
import unicodedata

DROP = {"fc", "afc", "cf", "sc", "ac", "as", "ssc", "us", "sv", "vfl", "vfb", "tsg", "rc", "ogc", "stade", "club", "de", "1"}
SHORT = {"utd": "united", "man": "manchester", "wolves": "wolverhampton", "spurs": "tottenham", "nott'm": "nottingham",
         "nottm": "nottingham", "sheffield weds": "sheffield wednesday", "m'gladbach": "monchengladbach",
         "ein": "eintracht", "dortmund": "dortmund", "paris sg": "paris saint germain", "psg": "paris saint germain"}


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ").replace("-", " ").replace(".", " ")
    for k, v in SHORT.items():
        s = re.sub(rf"\b{re.escape(k)}\b", v, s)
    words = [w for w in re.split(r"[^a-z0-9']+", s) if w and w not in DROP]
    return " ".join(words)


def matcher(espn_names: dict, aliases: dict) -> callable:
    """espn_names: {club_id: display name}; aliases: {(source, name): club_id}. Returns f(source, name) -> club_id | None."""
    by_norm = {}
    for cid, n in espn_names.items():
        by_norm.setdefault(norm(n), set()).add(cid)

    def find(source: str, name: str):
        if (source, name) in aliases:
            return aliases[(source, name)]
        k = norm(name)
        hits = by_norm.get(k, set())
        if len(hits) == 1:
            return next(iter(hits))
        # one name containing the other ("tottenham" in "tottenham hotspur"), only when it is unique
        cand = {c for n2, cs in by_norm.items() if k and (k in n2 or n2 in k) for c in cs}
        return next(iter(cand)) if len(cand) == 1 else None
    return find
