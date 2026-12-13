import os
import json
import time
import requests
from datetime import datetime, timedelta, timezone
from google import genai

FOOTBALL_API_KEY = os.environ.get("FOOTBALL_API_KEY")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

COMPETITIONS = ["PL", "PD", "SA", "BL1", "FL1", "CL"]

def load_previous_data():
    if os.path.exists("data.json"):
        try:
            with open("data.json", "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"stats": {"total_checked": 0, "hits": 0}, "matches": []}

def evaluate_finished_matches(prev_data):
    stats = prev_data.get("stats", {"total_checked": 0, "hits": 0})
    prev_matches = prev_data.get("matches", [])
    if not prev_matches:
        return stats

    headers = {"X-Auth-Token": FOOTBALL_API_KEY}
    yesterday = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%d")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    url = "https://api.football-data.org/v4/matches"
    params = {
        "dateFrom": yesterday,
        "dateTo": today,
        "status": "FINISHED",
        "competitions": ",".join(COMPETITIONS)
    }
    res = requests.get(url, headers=headers, params=params)
    if res.status_code != 200:
        return stats

    finished_results = {}
    for m in res.json().get("matches", []):
        m_id = m.get("id")
        score = m.get("score", {}).get("fullTime", {})
        if m_id and score.get("home") is not None:
            finished_results[m_id] = {
                "home": score["home"],
                "away": score["away"],
                "winner": m.get("score", {}).get("winner")
            }

    for pm in prev_matches:
        m_id = pm.get("id")
        if m_id in finished_results and not pm.get("evaluated"):
            actual = finished_results[m_id]
            pick = pm.get("market_code", "")
            won = False

            if pick == "1" and actual["winner"] == "HOME_TEAM":
                won = True
            elif pick == "2" and actual["winner"] == "AWAY_TEAM":
                won = True
            elif pick == "X" and actual["winner"] == "DRAW":
                won = True
            elif pick == "1X" and actual["winner"] in ["HOME_TEAM", "DRAW"]:
                won = True
            elif pick == "X2" and actual["winner"] in ["AWAY_TEAM", "DRAW"]:
                won = True
            elif pick == "OVER_1.5" and (actual["home"] + actual["away"]) >= 2:
                won = True
            elif pick == "OVER_2.5" and (actual["home"] + actual["away"]) >= 3:
                won = True

            stats["total_checked"] += 1
            if won:
                stats["hits"] += 1

    return stats

def get_standings():
    headers = {"X-Auth-Token": FOOTBALL_API_KEY}
    standings_map = {}
    for comp in COMPETITIONS:
        url = f"https://api.football-data.org/v4/competitions/{comp}/standings"
        res = requests.get(url, headers=headers)
        if res.status_code == 200:
            for table in res.json().get("standings", []):
                if table["type"] == "TOTAL":
                    for row in table["table"]:
                        standings_map[row["team"]["name"]] = {
                            "rank": row["position"],
                            "points": row["points"],
                            "played": row["playedGames"],
                            "won": row["won"],
                            "draw": row["draw"],
                            "lost": row["lost"],
                            "gf": row["goalsFor"],
                            "ga": row["goalsAgainst"],
                            "form": row.get("form", "N/A")
                        }
        time.sleep(1)
    return standings_map

def get_upcoming_matches(standings_map):
    now = datetime.now(timezone.utc)
    next_week = now + timedelta(days=7)

    url = "https://api.football-data.org/v4/matches"
    headers = {"X-Auth-Token": FOOTBALL_API_KEY}
    params = {
        "dateFrom": now.strftime("%Y-%m-%d"),
        "dateTo": next_week.strftime("%Y-%m-%d"),
        "status": "SCHEDULED,TIMED",
        "competitions": ",".join(COMPETITIONS)
    }

    res = requests.get(url, headers=headers, params=params)
    if res.status_code != 200:
        raise Exception(f"فشل جلب المباريات: {res.text}")

    matches_list = []
    for m in res.json().get("matches", []):
        match_time = datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00"))
        if match_time <= now:
            continue

        home = m["homeTeam"]["name"]
        away = m["awayTeam"]["name"]
        matches_list.append({
            "id": m["id"],
            "league": m["competition"]["name"],
            "utc_date": m["utcDate"],
            "home_team": home,
            "home_stats": standings_map.get(home, "غير متوفر"),
            "away_team": away,
            "away_stats": standings_map.get(away, "غير متوفر")
        })

    return matches_list

def analyze_and_build_coupons(matches):
    if not matches:
        return {"coupons": [], "matches": []}

    client = genai.Client(api_key=GEMINI_API_KEY)

    prompt = f"""
    أنت نظام تحليل رياضي احترافي لتطبيق "is pro"، مكون من فريق من 4 خبراء ذكاء اصطناعي:
    1. المحلل الإحصائي: يدرس الترتيب، النقاط، فارق الأهداف، وسلسلة النتائج (form).
    2. كاشف المفاجآت (محامي الشيطان): يبحث عن نقاط ضعف المرشح ويستبعد المباريات الفخ أو المتقاربة جداً.
    3. خبير أسواق الرهان (Stake / 1xBet): يحدد السوق الأنسب والأكثر أماناً لتحقيق أعلى احتمالية ربح.
    4. رئيس اللجنة: يعتمد فقط المباريات ذات الفوارق الواضحة ونسبة النجاح المرتفعة، ويبني منها 3 كوبونات جاهزة.

    قائمة المباريات القادمة المتاحة:
    {json.dumps(matches, ensure_ascii=False)}

    المطلوب:
    أولاً: استبعد المباريات المتقاربة أو الخطرة، واحتفظ فقط بأقوى المباريات المرشحة للنجاح (مرتبة من الأعلى احتمالاً إلى الأقل).
    ثانياً: ابنِ 3 كوبونات جاهزة للتطبيق على Stake أو 1xBet من هذه المباريات المختارة:
      - الكوبون الذهبي (الأكثر أماناً: 2 إلى 3 اختيارات مضمونة نسبياً بأسواق محافظة).
      - الكوبون المتوازن (تجميعة 4 إلى 5 اختيارات قوية بعائد جيد).
      - كوبون الأهداف (3 إلى 4 مباريات مرشحة لتجاوز 1.5 أو 2.5 هدف).

    أخرج النتيجة بصيغة JSON فقط وفق الهيكل التالي تماماً:
    {{
      "coupons": [
        {{
          "title": "اسم الكوبون (مثال: الكوبون الذهبي - الأعلى أماناً)",
          "type": "gold | balanced | goals",
          "estimated_win_rate": "نسبة النجاح التقديرية للكوبون (مثال: ~78%)",
          "cashout_tip": "نصيحة عملية متى تفعل السحب المبكر Cash Out",
          "selections": [
            {{
              "match": "الفريق المضيف × الفريق الضيف",
              "league": "الدوري",
              "time": "YYYY-MM-DD HH:MM UTC",
              "market": "السوق بصيغة Stake/1xBet (مثال: فوز المضيف (1) أو فرصة مزدوجة (1X) أو أكثر من 1.5 هدف)"
            }}
          ]
        }}
      ],
      "matches": [
        {{
          "id": 12345,
          "league": "اسم الدوري بالعربية",
          "utc_date": "YYYY-MM-DD HH:MM UTC",
          "match": "الفريق المضيف × الفريق الضيف (بالعربية)",
          "primary_bet": "الرهان الأساسي المقترح (مثال: فوز المضيف - 1)",
          "safe_bet": "الخيار البديل الأكثر أماناً (مثال: فرصة مزدوجة 1X أو أكثر من 1.5 هدف)",
          "market_code": "اختر كوداً واحداً فقط من هذه القائمة للرهان الأساسي: 1, 2, X, 1X, X2, OVER_1.5, OVER_2.5",
          "win_probability": 82,
          "debate": {{
            "statistician": "رأي المحلل الإحصائي بالأرقام",
            "skeptic": "تحذير كاشف المفاجآت",
            "strategist": "توصية خبير المخاطرة وكيفية الرهان"
          }}
        }}
      ]
    }}
    """

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config={"response_mime_type": "application/json"}
    )

    return json.loads(response.text)

def main():
    prev_data = load_previous_data()
    updated_stats = evaluate_finished_matches(prev_data)
    standings = get_standings()
    upcoming_matches = get_upcoming_matches(standings)
    ai_output = analyze_and_build_coupons(upcoming_matches)

    final_data = {
        "last_updated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "stats": updated_stats,
        "coupons": ai_output.get("coupons", []),
        "matches": sorted(ai_output.get("matches", []), key=lambda x: x.get("win_probability", 0), reverse=True)
    }

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(final_data, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
