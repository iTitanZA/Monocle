import sqlite3
import os
from pathlib import Path

def verify():
    localappdata = os.environ.get("LOCALAPPDATA")
    db_path = Path(localappdata) / "Monocle" / "monocle.db"
    
    if not db_path.exists():
        print(f"DB not found at {db_path}")
        return

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    
    query = """
    SELECT lg.installed_path, g.title, lg.platform_id, lg.platform_game_id
    FROM library_games lg
    JOIN games g ON g.id = lg.game_id 
    WHERE g.title LIKE '%Carnal Instinct%'
       OR lg.platform_game_id = '1495320'
    """
    
    rows = conn.execute(query).fetchall()
    
    if not rows:
        print("No library entries found for Carnal Instinct")
    else:
        for r in rows:
            print(f"Title: {r['title']}")
            print(f"Platform: {r['platform_id']}")
            print(f"External ID: {r['platform_game_id']}")
            print(f"Path: '{r['installed_path']}'")
            print("-" * 20)

    conn.close()

if __name__ == "__main__":
    verify()
