import json
from pathlib import Path

def analyze():
    path = Path("epic_full_list.json")
    if not path.exists():
        print("epic_full_list.json not found")
        return

    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    # Search for known games
    known_games = ["Death Stranding", "Control", "Cyberpunk", "Mortal Shell", "GRIME", "Saints Row", "Amnesia"]
    
    print("Analyzing known games:")
    for kw in known_games:
        for g in data:
            if kw.lower() in g.get("app_title", "").lower():
                cats = [c.get("path") for c in g.get("metadata", {}).get("categories", [])]
                print(f"  {g.get('app_title')}: {cats}")
                break

    print("\nAnalyzing likely non-games (Plugin, Asset, Template):")
    non_game_keywords = ["Plugin", "Asset", "Template", "UE", "Unreal Engine"]
    for kw in non_game_keywords:
        count = 0
        for g in data:
            if kw.lower() in g.get("app_title", "").lower():
                cats = [c.get("path") for c in g.get("metadata", {}).get("categories", [])]
                if count < 3:
                     print(f"  {g.get('app_title')}: {cats}")
                count += 1
        print(f"  ... found {count} items matching '{kw}'")

    # Common categories for games
    all_cats = {}
    for g in data:
        for c in g.get("metadata", {}).get("categories", []):
            p = c.get("path")
            all_cats[p] = all_cats.get(p, 0) + 1
    
    print("\nAll unique category paths:")
    for p, count in sorted(all_cats.items(), key=lambda x: x[1], reverse=True):
        print(f"  {p}: {count}")

if __name__ == "__main__":
    analyze()
