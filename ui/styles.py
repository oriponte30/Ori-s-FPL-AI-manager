"""All CSS lives here. Hooks use Streamlit's `st-key-<key>` classes (stable), not fragile DOM-structure chains."""

SILHOUETTE = ("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
              "<circle cx='50' cy='38' r='17' fill='%23b8c2cf'/><path d='M14 100c2-26 18-38 36-38s34 12 36 38z' "
              "fill='%23b8c2cf'/></svg>")

_SMALL = f"""
  .wp .face {{ width: 44px; height: 44px; }} .wp-n {{ font-size: 11px; }} .wp-m {{ font-size: 9.5px; }} .wp-pts {{ font-size: 10.5px; padding: 1px 6px; }}
  [class*="st-key-wp_grid"] [data-testid="stHorizontalBlock"] {{ gap: 4px !important; }}
  .block-container {{ padding-left: .6rem; padding-right: .6rem; }}
  .top-card {{ padding: 12px 14px; }} .top-card h1 {{ font-size: 1.5rem; }} .top-card .stats {{ text-align: left; }}
  [class*="st-key-pitch"], [class*="st-key-bench"] {{ padding-left: 2px; padding-right: 2px; }}
  [class*="st-key-pitch"] [data-testid="stHorizontalBlock"], [class*="st-key-bench"] [data-testid="stHorizontalBlock"] {{ flex-wrap: nowrap !important; gap: 2px !important; }}
  [class*="st-key-pitch"] [data-testid="stColumn"], [class*="st-key-bench"] [data-testid="stColumn"] {{ min-width: 0 !important; width: auto !important; flex: 1 1 0 !important; }}
  .pimg {{ width: 40px; height: 44px; }} .pimg img.shirt {{ width: 40px; }} .face {{ width: 46px; height: 46px; }}
  .pname {{ font-size: 10px; padding: 1px 4px; }} .pstat {{ font-size: 9.5px; padding: 1px 3px; }} .popp {{ font-size: 9px; padding: 1px 3px; }}
  .pname, .pstat, .popp {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }}
  .badge {{ min-width: 16px; height: 16px; font-size: 9px; right: -4px; }}
  .st-key-nav button p, .st-key-nav label p {{ font-size: 14px; }} .st-key-nav button {{ padding: 6px 10px; }}
  .empty-slot {{ min-height: 96px; }}
"""

APP_CSS = f"""
<style>
/* ---------- page ---------- */
.stApp {{ background: linear-gradient(135deg, #ff9a9e 0%, #fecfef 30%, #ffffff 60%, #a1c4fd 100%) !important; background-attachment: fixed !important; }}
[data-testid="stHeader"] {{ background: transparent; }}
.block-container {{ padding-top: 2.6rem; padding-bottom: 3rem; max-width: 1400px; }}
.top-card, .pcard, .dark-card, .rating, .transfer-row, .legend, .empty-slot, .warn-bar, .bench-title {{ font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; }}
.stApp h1, .stApp h2, .stApp h3, .stApp h4 {{ color: #1b2733; }}
[data-testid="stSidebar"] {{ background: rgba(255,255,255,0.78); backdrop-filter: blur(6px); }}

/* ---------- navigation (segmented control) ---------- */
.st-key-nav button[aria-checked="true"], .st-key-nav button[aria-pressed="true"], .st-key-nav button[data-selected="true"] {{ background: #e74c3c !important; border-color: #e74c3c !important; }}
.st-key-nav button[aria-checked="true"] p, .st-key-nav button[aria-pressed="true"] p, .st-key-nav button[data-selected="true"] p {{ color: #fff !important; }}
.st-key-nav button p, .st-key-nav label p {{ font-size: 17px; font-weight: 800; }}
.st-key-nav button {{ padding: 8px 18px; }}
.st-key-nav [data-testid="stElementContainer"] {{ margin-bottom: 6px; }}

/* ---------- header ---------- */
.top-card {{ background: rgba(255,255,255,0.92); padding: 18px 28px; border-radius: 20px; border: 3px solid #e3e8ee; box-shadow: 0 10px 25px rgba(0,0,0,0.12); display: flex; justify-content: space-between; align-items: center; margin-bottom: 18px; flex-wrap: wrap; gap: 10px; }}
.top-card h1 {{ font-size: 2.2rem; color: #e74c3c; font-weight: 900; margin: 0; padding: 0; line-height: 1.15; }}
.top-card .sub {{ color: #5d6d7e; font-size: 14px; margin-top: 2px; }}
.top-card .stats {{ text-align: right; }}
.top-card .stats .l1 {{ font-size: 1.15rem; color: #2c3e50; font-weight: 800; }}
.top-card .stats .l2 {{ font-size: 1.1rem; color: #27ae60; font-weight: 800; }}
.chip {{ display: inline-block; background: #eef2f7; color: #2c3e50; border-radius: 999px; padding: 2px 10px; font-size: 13px; font-weight: 700; margin-left: 6px; }}
.chip.red {{ background: #fdecea; color: #c0392b; }} .chip.green {{ background: #e8f8ef; color: #1e8449; }} .chip.gold {{ background: #fff4d6; color: #9a6b00; }}
.warn-bar {{ background: rgba(231,76,60,.92); padding: 12px; border-radius: 10px; color: #fff; font-weight: 700; text-align: center; margin-bottom: 14px; }}

/* ---------- rating ---------- */
.rating {{ background: rgba(255,255,255,.9); border-radius: 16px; padding: 14px 20px; border: 2px solid #e3e8ee; margin-bottom: 14px; }}
.rating .num {{ font-size: 34px; font-weight: 900; color: #27ae60; line-height: 1; }}
.rating .bar {{ height: 12px; border-radius: 8px; background: #e6ebf1; overflow: hidden; margin: 8px 0 4px; }}
.rating .bar > div {{ height: 100%; background: linear-gradient(90deg, #e74c3c, #f1c40f, #27ae60); }}
.rating .cap {{ color: #5d6d7e; font-size: 13px; }}

/* ---------- pitch ---------- */
[class*="st-key-pitch"] {{ background-color: #3b823e; background-image: repeating-linear-gradient(0deg, transparent, transparent 9%, rgba(0,0,0,0.07) 9%, rgba(0,0,0,0.07) 18%); border: 4px solid #fff; border-radius: 12px; padding: 34px 8px 14px; position: relative; overflow: hidden; box-shadow: 0 14px 28px rgba(0,0,0,.4); margin-bottom: 20px; gap: .6rem; }}
[class*="st-key-pitch"] > div {{ position: relative; z-index: 2; }}
[class*="st-key-pitch"] [data-testid="stElementContainer"]:has(.pitch-lines) {{ position: absolute !important; inset: 0; z-index: 1 !important; pointer-events: none; height: 100% !important; }}
.pitch-lines div {{ position: absolute; border: 4px solid rgba(255,255,255,.85); pointer-events: none; }}
.pl-half {{ top: 0; left: 0; right: 0; height: 0; border-width: 4px 0 0 0 !important; }}
.pl-circle {{ top: -70px; left: calc(50% - 70px); width: 140px; height: 140px; border-radius: 50%; }}
.pl-box {{ bottom: 0; left: 20%; right: 20%; height: 30%; border-bottom: none !important; }}
.pl-goal {{ bottom: 0; left: 35%; right: 35%; height: 11%; border-bottom: none !important; }}
[class*="st-key-pitch"] [data-testid="stHorizontalBlock"] {{ align-items: stretch; justify-content: center; }}

/* ---------- bench ---------- */
[class*="st-key-bench"] {{ background: rgba(15,20,25,.93); border: 2px dashed #00ff85; border-radius: 15px; padding: 14px 10px 12px; box-shadow: 0 10px 30px rgba(0,0,0,.45); margin-bottom: 20px; }}
.bench-title {{ color: #fff; text-align: center; margin: 0 0 6px; font-size: 1.2rem; font-weight: 900; letter-spacing: 2px; }}

/* ---------- click-through cards: the real Streamlit button is stretched invisibly over the card ---------- */
[class*="st-key-card_"] {{ position: relative; gap: 0 !important; }}
[class*="st-key-cbtn_"] {{ position: absolute !important; inset: 0; z-index: 5; margin: 0 !important; width: 100% !important; height: 100% !important; }}
[class*="st-key-cbtn_"] > div, [class*="st-key-cbtn_"] [data-testid="stButton"] {{ width: 100% !important; height: 100% !important; }}
[class*="st-key-cbtn_"] :is(div, span) {{ width: 100% !important; height: 100% !important; }}   /* the help-tooltip wrappers sit between the container and the button and would otherwise cap it at one text line */
[class*="st-key-card_"] [data-testid="stMarkdown"], [class*="st-key-card_"] [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}   /* so the card's box is as tall as the card itself and the overlay covers all of it */
[class*="st-key-cbtn_"] button {{ width: 100% !important; height: 100% !important; min-height: 0 !important; opacity: 0; cursor: pointer; padding: 0 !important; }}
[class*="st-key-card_"]:hover .pcard {{ border-color: #00ff85; background: rgba(0,255,133,.16); transform: translateY(-2px) scale(1.02); }}

.pcard {{ pointer-events: none; display: flex; flex-direction: column; align-items: center; justify-content: flex-start; padding: 6px 4px 7px; border-radius: 12px; border: 2px solid transparent; transition: all .15s ease; width: 100%; box-sizing: border-box; position: relative; }}
.pcard.dark {{ background: rgba(20,25,30,.95); border: 1px solid #444; }}
.pcard.out {{ opacity: .38; filter: grayscale(.6); }}
.pcard.target {{ border-color: #f1c40f; background: rgba(241,196,15,.18); }}
.pcard.source {{ border-color: #00ff85; background: rgba(0,255,133,.28); }}
.pimg {{ position: relative; width: 62px; height: 66px; display: flex; align-items: flex-end; justify-content: center; }}
.pimg img.shirt {{ width: 60px; height: auto; display: block; margin: 0 auto; }}
.face {{ position: relative; width: 66px; height: 66px; border-radius: 50%; background-color: #e6ebf1; background-image: url("{SILHOUETTE}"); background-position: center; background-size: 80%; background-repeat: no-repeat; overflow: hidden; border: 2px solid #fff; box-sizing: border-box; flex: none; }}
.face.big {{ width: 92px; height: 92px; border-color: #00ff85; }}
.badge {{ position: absolute; top: -4px; right: -8px; min-width: 20px; height: 20px; border-radius: 50%; background: #111; color: #fff; font-size: 11px; font-weight: 900; display: flex; align-items: center; justify-content: center; border: 2px solid #00ff85; padding: 0 2px; box-sizing: border-box; }}
.badge.v {{ border-color: #bbb; }}
.pstate {{ position: absolute; top: -4px; left: -8px; font-size: 14px; }}
.pname {{ background: rgba(0,0,0,.86); color: #fff !important; font-size: 13px; font-weight: 900; padding: 2px 8px; border-radius: 6px; margin-top: 4px; border: 1px solid #555; white-space: nowrap; max-width: 100%; overflow: hidden; text-overflow: ellipsis; box-sizing: border-box; }}
.pstat {{ background: rgba(0,0,0,.86); color: #00ff85 !important; font-size: 12px; font-weight: 700; padding: 2px 6px; border-radius: 6px; margin-top: 3px; border: 1px solid #00ff85; text-align: center; line-height: 1.25; max-width: 100%; box-sizing: border-box; }}
.popp {{ font-size: 11px; font-weight: 800; padding: 1px 7px; border-radius: 6px; margin-top: 3px; color: #111 !important; max-width: 100%; text-align: center; line-height: 1.2; box-sizing: border-box; }}
.popp.f1, .popp.f2 {{ background: #00e676; }} .popp.f3 {{ background: #e0e0e0; }} .popp.f4 {{ background: #ff7043; color: #fff !important; }} .popp.f5 {{ background: #c62828; color: #fff !important; }} .popp.f0 {{ background: #90a4ae; }}
.pmeta {{ color: #b8c2cf !important; font-size: 11px; margin-top: 2px; }}
.slot-tag {{ background: #00ff85; color: #111 !important; font-size: 11px; font-weight: 900; padding: 1px 8px; border-radius: 6px; margin-bottom: 3px; }}
.empty-slot {{ border: 2px dashed #00ff85; background: rgba(0,0,0,.45); border-radius: 12px; display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 132px; pointer-events: none; width: 100%; box-sizing: border-box; }}
.empty-slot span {{ color: #fff !important; font-weight: 800; }}

/* ---------- dark info cards ---------- */
.dark-card {{ background: rgba(15,20,25,.95); border: 2px solid #00ff85; border-radius: 15px; padding: 20px 24px; box-shadow: 0 10px 40px rgba(0,0,0,.5); margin-bottom: 18px; }}
.dark-card, .dark-card * {{ color: #fff; }}
.dark-card h1 {{ margin: 0; font-size: 28px; color: #fff; }} .dark-card h3 {{ margin: 0 0 8px; color: #fff; }}
.dark-card .accent {{ color: #00ff85 !important; }}
.dark-card hr {{ margin: 6px 0; border-color: #3a444f; }}
.bd-row {{ display: flex; align-items: center; gap: 8px; font-size: 13px; margin: 3px 0; }}
.bd-row .nm {{ width: 108px; color: #cfd8e3 !important; }} .bd-row .val {{ width: 46px; text-align: right; font-weight: 800; }}
.bd-row .bar {{ flex: 1; height: 8px; background: #26303a; border-radius: 6px; overflow: hidden; }} .bd-row .bar > div {{ height: 100%; background: #00ff85; }} .bd-row .bar > div.neg {{ background: #ff7043; }}
.transfer-row {{ display: flex; align-items: center; gap: 12px; background: rgba(255,255,255,.92); padding: 10px 14px; border-radius: 14px; border: 1px solid #e3e8ee; border-left: 6px solid #b2bec3; box-shadow: 0 3px 10px rgba(0,0,0,.08); min-height: 60px; flex-wrap: wrap; color: #1b2733; transition: all .15s ease; }}
.transfer-row.out {{ border-left-color: #e74c3c; background: linear-gradient(90deg, rgba(231,76,60,.16), rgba(255,255,255,.93) 60%); }}
.transfer-row.in {{ border-left-color: #27ae60; background: linear-gradient(90deg, rgba(46,204,113,.20), rgba(255,255,255,.93) 60%); }}
.transfer-row .tag {{ font-weight: 900; font-size: 12px; letter-spacing: 1px; padding: 2px 9px; border-radius: 999px; color: #fff; background: #e74c3c; }}
.transfer-row.in .tag {{ background: #27ae60; }}
.transfer-row .tname {{ font-weight: 800; font-size: 16px; color: #1b2733; }}
.transfer-row .tprice {{ color: #636e72; font-weight: 600; margin-left: 4px; }}
.transfer-row .delta {{ flex-basis: 100%; margin-left: 58px; font-weight: 800; font-size: 13px; color: #1e8449; }}
.transfer-row .face {{ width: 44px; height: 44px; border-width: 1px; }}
[class*="st-key-card_tr_"]:hover .transfer-row {{ box-shadow: 0 6px 18px rgba(0,0,0,.18); transform: translateY(-1px); border-color: #00c46a; }}
.tdo, .twait {{ border-radius: 14px; padding: 12px 16px; font-size: 17px; font-weight: 700; margin: 4px 0 2px; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.tdo {{ background: #e3f8ec; border: 2px solid #27ae60; color: #14532d; }}
.twait {{ background: #fff3cd; border: 2px solid #f0a500; color: #5c4300; font-size: 18px; }}
.twait b, .tdo b {{ font-weight: 900; }}
.verdict {{ border-radius: 18px; padding: 18px 22px; margin: 8px 0 14px; display: flex; gap: 18px; align-items: center; color: #1b2733; box-shadow: 0 6px 20px rgba(0,0,0,.10); font-family: 'Segoe UI', Tahoma, sans-serif; }}
.verdict .vicon {{ font-size: 44px; line-height: 1; }}
.verdict .vtitle {{ font-size: 27px; font-weight: 900; line-height: 1.15; }}
.verdict .vsub {{ font-size: 15px; color: #44525f; margin-top: 5px; }}
.verdict.go {{ background: linear-gradient(90deg, rgba(46,204,113,.38), rgba(255,255,255,.94)); border: 2px solid #27ae60; }}
.verdict.roll {{ background: linear-gradient(90deg, rgba(52,152,219,.34), rgba(255,255,255,.94)); border: 2px solid #2e86de; }}
.verdict.mixed {{ background: linear-gradient(90deg, rgba(240,165,0,.38), rgba(255,255,255,.94)); border: 2px solid #f0a500; }}
.verdict.neutral {{ background: rgba(255,255,255,.94); border: 2px solid #b2bec3; }}
.ptw {{ overflow-x: auto; border-radius: 16px; background: rgba(255,255,255,.92); border: 1px solid #e3e8ee; box-shadow: 0 4px 16px rgba(0,0,0,.07); margin: 6px 0 14px; }}
.ptable {{ width: 100%; border-collapse: collapse; font-family: 'Segoe UI', Tahoma, sans-serif; font-size: 14px; color: #1b2733; }}
.ptable th {{ text-align: left; padding: 10px 14px; font-size: 12px; text-transform: uppercase; letter-spacing: .6px; color: #fff; background: linear-gradient(90deg, #e74c3c, #ff7b6b); white-space: nowrap; }}
.ptable th.num, .ptable td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
.ptable td {{ padding: 9px 14px; border-top: 1px solid #eef2f7; }}
.ptable tbody tr:nth-child(even) td {{ background: rgba(0,0,0,.025); }}
.ptable tbody tr.me td {{ background: rgba(46,204,113,.20); font-weight: 800; }}
.ptable tbody tr.ai td {{ background: rgba(52,152,219,.16); font-weight: 800; }}
.ptable .pos {{ color: #1e8449; font-weight: 800; }} .ptable .neg {{ color: #c0392b; font-weight: 800; }}
.legend {{ color: #5d6d7e; font-size: 13px; margin: 2px 0 10px; }}
.live-pill {{ display: inline-flex; align-items: center; gap: 6px; background: #fdecea; color: #c0392b; border: 1px solid #f5b7b1; border-radius: 999px; padding: 2px 11px 2px 9px; font: 800 12px 'Segoe UI', sans-serif; letter-spacing: .8px; text-transform: uppercase; vertical-align: middle; }}
.live-pill i {{ width: 8px; height: 8px; border-radius: 50%; background: #e74c3c; animation: livepulse 1.4s ease-in-out infinite; }}
.live-pill.final {{ background: #eaf6ee; color: #1e8449; border-color: #b7e1c4; }} .live-pill.final i {{ background: #27ae60; animation: none; }}
@keyframes livepulse {{ 0%, 100% {{ opacity: 1; transform: scale(1); }} 50% {{ opacity: .35; transform: scale(.7); }} }}
.pcard.pts-hi .pstat {{ background: #f1c40f; color: #111 !important; border-color: #f1c40f; }}
.pcard.pts-neg .pstat {{ background: #c62828; color: #fff !important; border-color: #ff8a80; }}
.pcard.pts-wait .pstat {{ background: rgba(255,255,255,.2); color: #eef3f8 !important; border-color: rgba(255,255,255,.4); font-weight: 600; }}
.pcard.pts-bench {{ opacity: .82; }}
.pcard.pts-live .pstat::before {{ content: "● "; color: #ff5252; }}
.ai-note {{ background: rgba(255,255,255,.78); border: 1px solid #e3e8ee; border-radius: 14px; padding: 10px 14px; color: #34495e; font-size: 13.5px; margin: 4px 0 12px; font-family: 'Segoe UI', Tahoma, sans-serif; }}

/* ---------- stat tiles, section headings ---------- */
.tiles {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 6px 0 16px; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.tile {{ background: rgba(255,255,255,.94); border: 1px solid #e3e8ee; border-top: 4px solid #b2bec3; border-radius: 16px; padding: 12px 16px 12px; box-shadow: 0 4px 14px rgba(0,0,0,.07); }}
.tile.good {{ border-top-color: #27ae60; }} .tile.bad {{ border-top-color: #e74c3c; }} .tile.gold {{ border-top-color: #f1c40f; }} .tile.blue {{ border-top-color: #2e86de; }}
.tile .tl {{ font-size: 11.5px; font-weight: 800; letter-spacing: .7px; text-transform: uppercase; color: #6b7a89; }}
.tile .tv {{ font-size: 30px; font-weight: 900; line-height: 1.15; color: #1b2733; font-variant-numeric: tabular-nums; }}
.tile.good .tv {{ color: #1e8449; }} .tile.bad .tv {{ color: #c0392b; }}
.tile .ts {{ font-size: 12.5px; color: #6b7a89; margin-top: 1px; }}
.sec-h {{ display: flex; align-items: baseline; gap: 10px; margin: 22px 0 8px; font-family: 'Segoe UI', Tahoma, sans-serif; flex-wrap: wrap; }}
.sec-ic {{ font-size: 22px; }} .sec-t {{ font-size: 21px; font-weight: 900; color: #1b2733; }} .sec-s {{ font-size: 13px; color: #6b7a89; }}
.sec-h::after {{ content: ""; flex: 1; min-width: 40px; height: 3px; border-radius: 3px; background: linear-gradient(90deg, #e74c3c, rgba(231,76,60,0)); align-self: center; }}
[class*="st-key-chart_"] {{ background: rgba(255,255,255,.94); border: 1px solid #e3e8ee; border-radius: 18px; padding: 14px 18px 8px; box-shadow: 0 4px 16px rgba(0,0,0,.07); }}
.ch-t {{ font-weight: 900; font-size: 15px; color: #1b2733; font-family: 'Segoe UI', Tahoma, sans-serif; }} .ch-s {{ font-size: 12.5px; color: #6b7a89; margin-bottom: 4px; font-family: 'Segoe UI', Tahoma, sans-serif; }}

/* ---------- moves checklist (numbered timeline) ---------- */
.mv {{ font-family: 'Segoe UI', Tahoma, sans-serif; margin: 6px 0 12px; color: #1b2733; }}
.mv-top {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 14px; }}
.mv-chip {{ background: #fff; border: 1px solid #e3e8ee; border-radius: 999px; padding: 5px 14px; font-weight: 800; font-size: 13.5px; box-shadow: 0 2px 6px rgba(0,0,0,.05); }}
.mv-chip.ok {{ background: #e3f8ec; border-color: #27ae60; color: #14532d; }} .mv-chip.bad {{ background: #fdecea; border-color: #e74c3c; color: #a93226; }} .mv-chip.gold {{ background: #fff4d6; border-color: #f1c40f; color: #7a5a00; }}
.mv-steps {{ position: relative; display: flex; flex-direction: column; gap: 14px; }}
.mv-steps::before {{ content: ""; position: absolute; left: 17px; top: 18px; bottom: 18px; width: 3px; background: linear-gradient(#e74c3c, #ffb3a8); border-radius: 3px; opacity: .55; }}
.mv-step {{ position: relative; padding-left: 52px; }}
.mv-num {{ position: absolute; left: 0; top: 6px; width: 36px; height: 36px; border-radius: 50%; background: linear-gradient(135deg, #e74c3c, #ff7b6b); color: #fff; font-weight: 900; font-size: 16px; display: flex; align-items: center; justify-content: center; box-shadow: 0 4px 10px rgba(231,76,60,.4); border: 3px solid #fff; box-sizing: border-box; }}
.mv-card {{ background: rgba(255,255,255,.95); border: 1px solid #e3e8ee; border-radius: 16px; padding: 12px 16px 14px; box-shadow: 0 4px 14px rgba(0,0,0,.07); }}
.mv-h {{ display: flex; align-items: baseline; gap: 10px; font-weight: 900; font-size: 17px; margin-bottom: 10px; flex-wrap: wrap; }}
.mv-sub {{ font-size: 12.5px; font-weight: 600; color: #6b7a89; }}
.mv-pill {{ margin-left: auto; border-radius: 999px; padding: 2px 11px; font-size: 12.5px; font-weight: 800; color: #fff; align-self: center; }}
.mv-pill.ok {{ background: #1e8449; }} .mv-pill.bad {{ background: #e74c3c; }}
.mv-tr {{ display: flex; align-items: stretch; gap: 8px; margin-top: 8px; flex-wrap: wrap; }}
.mv-tr:first-of-type {{ margin-top: 0; }}
.mv-out, .mv-in {{ position: relative; flex: 1 1 230px; display: flex; align-items: center; gap: 10px; border-radius: 14px; padding: 8px 12px; border: 1px solid transparent; }}
.mv-out {{ background: linear-gradient(90deg, rgba(231,76,60,.16), rgba(255,255,255,.9)); border-color: rgba(231,76,60,.35); border-left: 5px solid #e74c3c; }}
.mv-in {{ background: linear-gradient(90deg, rgba(46,204,113,.20), rgba(255,255,255,.9)); border-color: rgba(39,174,96,.4); border-left: 5px solid #27ae60; }}
.mv-out img.shirt, .mv-in img.shirt {{ width: 34px; height: auto; flex: none; }}
.mv-pn {{ display: flex; flex-direction: column; min-width: 0; line-height: 1.25; }} .mv-pn b {{ font-size: 16px; font-weight: 900; }} .mv-pn i {{ font-style: normal; font-size: 12.5px; color: #6b7a89; font-weight: 600; }}
.mv-tag {{ margin-left: auto; font-size: 10.5px; font-weight: 900; letter-spacing: 1.2px; padding: 2px 9px; border-radius: 999px; color: #fff; }}
.mv-out .mv-tag {{ background: #e74c3c; }} .mv-in .mv-tag {{ background: #27ae60; }}
.mv-arrow {{ align-self: center; color: #e74c3c; font-weight: 900; font-size: 18px; }}
.mv-caps {{ display: flex; gap: 12px; flex-wrap: wrap; }}
.mv-capcard {{ display: flex; align-items: center; gap: 12px; flex: 1 1 240px; background: linear-gradient(90deg, rgba(241,196,15,.22), rgba(255,255,255,.9)); border: 1px solid #f1c40f; border-radius: 14px; padding: 8px 14px; }}
.mv-capcard.vc {{ background: linear-gradient(90deg, rgba(178,190,195,.25), rgba(255,255,255,.9)); border-color: #b2bec3; }}
.mv-capcard .face {{ width: 52px; height: 52px; }} .mv-capcard b {{ font-size: 17px; font-weight: 900; margin-left: 6px; }} .mv-capcard i {{ display: block; font-style: normal; font-size: 12.5px; color: #6b7a89; font-weight: 600; }}
.mv-cap {{ display: inline-flex; align-items: center; justify-content: center; width: 22px; height: 22px; border-radius: 50%; background: #111; color: #00ff85; font-weight: 900; font-size: 12px; border: 2px solid #00ff85; box-sizing: border-box; }}
.mv-cap.vc {{ color: #fff; border-color: #888; }}
.mv-line {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 5px 0; border-top: 1px dashed #e3e8ee; }} .mv-line:first-child {{ border-top: none; }}
.mv-pos {{ width: 44px; text-align: center; font-size: 11px; font-weight: 900; letter-spacing: .5px; border-radius: 8px; padding: 3px 0; color: #fff; background: #636e72; margin-right: 4px; }}
.mv-pos.GKP {{ background: #f39c12; }} .mv-pos.DEF {{ background: #2e86de; }} .mv-pos.MID {{ background: #27ae60; }} .mv-pos.FWD {{ background: #e74c3c; }}
.mv-pl {{ display: flex; flex-wrap: wrap; gap: 8px; }}
.mv-p {{ background: #eef2f7; border-radius: 999px; padding: 4px 13px; font-weight: 800; font-size: 14px; }}
.mv-p-b {{ background: #1b2733; color: #fff; border-radius: 999px; padding: 4px 12px 4px 6px; font-weight: 800; font-size: 14px; display: inline-flex; align-items: center; gap: 7px; }}
.mv-p-b em {{ font-style: normal; background: #00ff85; color: #111; border-radius: 50%; width: 20px; height: 20px; display: inline-flex; align-items: center; justify-content: center; font-size: 11px; font-weight: 900; }}
.mv-p-b small {{ color: #8fa1b3; font-size: 11px; font-weight: 700; }}

/* ---------- planner week cards ---------- */
[class*="st-key-wk_"] {{ background: rgba(255,255,255,.95); border: 1px solid #e3e8ee; border-left: 6px solid #e74c3c; border-radius: 18px; padding: 14px 18px 12px; box-shadow: 0 4px 16px rgba(0,0,0,.08); margin-bottom: 8px; }}
.wk-h {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.wk-gw {{ background: linear-gradient(135deg, #e74c3c, #ff7b6b); color: #fff; font-weight: 900; font-size: 15px; border-radius: 12px; padding: 5px 14px; box-shadow: 0 3px 8px rgba(231,76,60,.35); }}
.wk-t {{ font-weight: 900; font-size: 18px; color: #1b2733; }}
.wk-pill {{ border-radius: 999px; padding: 3px 12px; font-size: 13px; font-weight: 800; background: #eef2f7; color: #2c3e50; }}
.wk-pill.good {{ background: #e3f8ec; color: #14532d; }} .wk-pill.bad {{ background: #fdecea; color: #a93226; }}
.wk-sub {{ color: #6b7a89; font-size: 13px; margin: 6px 0 4px; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.wk-foot {{ margin-top: 8px; padding-top: 8px; border-top: 1px dashed #e3e8ee; color: #44525f; font-size: 13.5px; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.wk-foot b {{ color: #1b2733; }}

/* ---------- what-if ---------- */
.wi-pts {{ font-weight: 900; font-size: 16px; min-width: 84px; }} .wi-pts i {{ font-style: normal; color: #e74c3c; }} .wi-pts b {{ color: #1b2733; }}
.wi-notes {{ flex: 1 1 200px; display: flex; flex-wrap: wrap; gap: 6px; }}
.wi-n {{ border-radius: 999px; padding: 3px 11px; font-size: 13px; font-weight: 800; background: #eef2f7; color: #2c3e50; }}
.wi-n.t {{ background: #e3f0ff; color: #0b4a99; }} .wi-n.l {{ background: #e8f8ef; color: #14532d; }} .wi-n.c {{ background: #fff4d6; color: #7a5a00; }} .wi-n.h {{ background: #fdecea; color: #a93226; }}

/* ---------- season rows ---------- */
.aud {{ display: flex; flex-direction: column; gap: 8px; font-family: 'Segoe UI', Tahoma, sans-serif; margin: 6px 0 12px; }}
.aud-r {{ display: flex; align-items: center; gap: 10px; background: rgba(255,255,255,.95); border: 1px solid #e3e8ee; border-radius: 14px; padding: 8px 12px; box-shadow: 0 3px 10px rgba(0,0,0,.05); flex-wrap: wrap; color: #1b2733; }}
.aud-gw {{ background: #1b2733; color: #00ff85; font-weight: 900; font-size: 12.5px; border-radius: 9px; padding: 4px 10px; min-width: 46px; text-align: center; }}
.aud-p {{ flex: 1 1 150px; border-radius: 10px; padding: 5px 11px; font-weight: 800; font-size: 14.5px; display: flex; justify-content: space-between; gap: 8px; border-left: 4px solid; }}
.aud-p i {{ font-style: normal; font-weight: 700; font-size: 12.5px; color: #5d6d7e; white-space: nowrap; }}
.aud-p.out {{ background: #fdecea; border-color: #e74c3c; }} .aud-p.in {{ background: #e8f8ef; border-color: #27ae60; }} .aud-p.cap {{ background: #fff4d6; border-color: #f1c40f; }} .aud-p.best {{ background: #eef2f7; border-color: #b2bec3; }}
.aud-ar {{ color: #e74c3c; font-weight: 900; }}
.aud-d {{ min-width: 54px; text-align: center; border-radius: 999px; padding: 3px 11px; font-weight: 900; font-size: 14px; background: #eef2f7; color: #44525f; }}
.aud-d.pos {{ background: #27ae60; color: #fff; }} .aud-d.neg {{ background: #e74c3c; color: #fff; }}
.lg {{ display: flex; flex-direction: column; gap: 6px; font-family: 'Segoe UI', Tahoma, sans-serif; margin: 6px 0 14px; }}
.lg-r {{ display: grid; grid-template-columns: 40px minmax(150px, 2fr) 70px 80px 64px minmax(110px, 1.3fr) minmax(90px, 1fr) minmax(90px, 1fr); gap: 10px; align-items: center; background: rgba(255,255,255,.95); border: 1px solid #e3e8ee; border-radius: 14px; padding: 8px 14px; color: #1b2733; box-shadow: 0 3px 10px rgba(0,0,0,.05); font-size: 14px; }}
.lg-r.hd {{ background: linear-gradient(90deg, #e74c3c, #ff7b6b); color: #fff; font-size: 11.5px; font-weight: 800; letter-spacing: .6px; text-transform: uppercase; box-shadow: none; border: none; padding: 7px 14px; }}
.lg-r.me {{ background: linear-gradient(90deg, rgba(46,204,113,.28), rgba(255,255,255,.95)); border-color: #27ae60; border-left: 6px solid #27ae60; }}
.lg-rk {{ width: 30px; height: 30px; border-radius: 50%; background: #eef2f7; display: flex; align-items: center; justify-content: center; font-weight: 900; font-size: 13px; }}
.lg-rk.g1 {{ background: #f1c40f; }} .lg-rk.g2 {{ background: #cfd6dd; }} .lg-rk.g3 {{ background: #e0a370; }}
.lg-m b {{ display: block; font-weight: 900; }} .lg-m i {{ font-style: normal; color: #6b7a89; font-size: 12px; }}
.lg-n {{ text-align: right; font-weight: 800; font-variant-numeric: tabular-nums; }}
.lg-gap {{ text-align: center; border-radius: 999px; padding: 2px 8px; font-weight: 800; font-size: 13px; background: #eef2f7; }} .lg-gap.pos {{ background: #e3f8ec; color: #14532d; }} .lg-gap.neg {{ background: #fdecea; color: #a93226; }}
.lg-cap {{ font-weight: 700; }}
.lg-ov {{ display: flex; align-items: center; gap: 6px; font-size: 12.5px; font-weight: 800; }}
.lg-ov .bar {{ flex: 1; height: 8px; border-radius: 6px; background: #e6ebf1; overflow: hidden; }} .lg-ov .bar > div {{ height: 100%; background: linear-gradient(90deg, #2e86de, #74b9ff); }}
.lg-ch {{ display: flex; gap: 4px; flex-wrap: wrap; }} .lg-ch span {{ background: #1b2733; color: #00ff85; border-radius: 6px; padding: 1px 6px; font-size: 11px; font-weight: 900; }}
.own-r {{ display: flex; align-items: center; gap: 10px; background: rgba(255,255,255,.95); border: 1px solid #e3e8ee; border-radius: 12px; padding: 7px 12px; margin-bottom: 6px; font-family: 'Segoe UI', Tahoma, sans-serif; color: #1b2733; }}
.own-r b {{ min-width: 110px; font-weight: 900; }} .own-r .bar {{ flex: 1; height: 9px; background: #e6ebf1; border-radius: 6px; overflow: hidden; }} .own-r .bar > div {{ height: 100%; border-radius: 6px; }}
.own-r.dif .bar > div {{ background: linear-gradient(90deg, #27ae60, #7bed9f); }} .own-r.tpl .bar > div {{ background: linear-gradient(90deg, #e74c3c, #ff9f93); }}
.own-r span {{ font-weight: 800; font-size: 13px; min-width: 44px; text-align: right; }} .own-r em {{ font-style: normal; background: #1b2733; color: #00ff85; font-size: 12px; font-weight: 800; border-radius: 8px; padding: 2px 8px; }}
/* ---------- rival squad viewer ---------- */
.rv {{ font-family: 'Segoe UI', Tahoma, sans-serif; color: #1b2733; margin: 8px 0 16px; }}
.rv-h {{ display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; background: rgba(255,255,255,.95); border: 1px solid #e3e8ee; border-radius: 16px 16px 0 0; padding: 10px 16px; }}
.rv-h b {{ font-size: 18px; font-weight: 900; margin-right: 8px; }} .rv-h i {{ font-style: normal; color: #6b7a89; font-size: 13px; }} .rv-s {{ font-size: 13.5px; color: #44525f; font-weight: 600; }}
.rv-pitch {{ background-color: #3b823e; background-image: repeating-linear-gradient(0deg, transparent, transparent 9%, rgba(0,0,0,0.07) 9%, rgba(0,0,0,0.07) 18%); border: 3px solid #fff; padding: 14px 6px 8px; display: flex; flex-direction: column; gap: 10px; }}
.rv-line {{ display: flex; justify-content: center; gap: 8px; flex-wrap: wrap; }}
.rv-p {{ position: relative; width: 104px; display: flex; flex-direction: column; align-items: center; background: rgba(15,20,25,.88); border: 2px solid transparent; border-radius: 12px; padding: 6px 4px 6px; text-align: center; }}
.rv-p.mine {{ border-color: #00ff85; box-shadow: 0 0 10px rgba(0,255,133,.45); }}
.rv-p img.shirt {{ width: 38px; height: auto; }} .rv-p b {{ color: #fff; font-size: 13px; font-weight: 900; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; margin-top: 2px; }}
.rv-p i {{ font-style: normal; color: #b8c2cf; font-size: 11px; }} .rv-p em {{ font-style: normal; color: #00ff85; font-size: 11.5px; font-weight: 800; }}
.rv-b {{ position: absolute; top: -6px; right: -4px; width: 20px; height: 20px; border-radius: 50%; font-size: 11px; font-weight: 900; display: flex; align-items: center; justify-content: center; background: #111; color: #00ff85; border: 2px solid #00ff85; }}
.rv-b.v {{ color: #fff; border-color: #aaa; }}
.rv-bench {{ display: flex; gap: 8px; flex-wrap: wrap; justify-content: center; align-items: center; background: rgba(15,20,25,.94); border: 2px dashed #00ff85; border-radius: 0 0 16px 16px; padding: 10px 8px; }}
.rv-bench > span {{ color: #00ff85; font-weight: 900; font-size: 12px; letter-spacing: 2px; margin-right: 6px; }}
.rv-key {{ font-size: 12px; color: #6b7a89; margin-top: 6px; }} .rv-sw {{ display: inline-block; width: 12px; height: 12px; border: 2px solid #00ff85; border-radius: 4px; background: #1b2733; vertical-align: -2px; }}
.lg-d {{ display: block; }}
.lg-d > summary {{ list-style: none; cursor: pointer; transition: box-shadow .15s ease, transform .15s ease; }}
.lg-d > summary::-webkit-details-marker {{ display: none; }}
.lg-d > summary:hover {{ box-shadow: 0 6px 18px rgba(0,0,0,.14); transform: translateY(-1px); }}
.lg-chev {{ display: inline-block; color: #e74c3c; font-size: 12px; transition: transform .15s ease; }}
.lg-d[open] .lg-chev {{ transform: rotate(180deg); }}
.lg-d[open] > summary {{ border-bottom-left-radius: 0; border-bottom-right-radius: 0; }}
.lg-r.hd small {{ text-transform: none; font-weight: 600; letter-spacing: 0; opacity: .85; }}
.lg-body {{ background: rgba(255,255,255,.97); border: 1px solid #e3e8ee; border-top: none; border-radius: 0 0 14px 14px; padding: 10px 16px 12px; margin-top: -2px; color: #1b2733; box-shadow: 0 6px 16px rgba(0,0,0,.08); }}
.sq-top {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 6px; }}
.sq-key {{ margin-left: auto; font-size: 12px; color: #6b7a89; font-weight: 600; }}
.sq-p {{ position: relative; display: inline-flex; align-items: center; gap: 6px; background: #eef2f7; border-radius: 999px; padding: 4px 12px; font-weight: 800; font-size: 14px; }}
.sq-p small {{ color: #6b7a89; font-weight: 700; font-size: 11px; }}
.sq-p.mine {{ background: #e3f8ec; box-shadow: inset 0 0 0 2px #27ae60; }}
.sq-sh {{ color: #27ae60; font-size: 11px; }}
.sq-p em {{ font-style: normal; display: inline-flex; align-items: center; justify-content: center; width: 19px; height: 19px; border-radius: 50%; font-size: 11px; font-weight: 900; background: #111; color: #00ff85; border: 2px solid #00ff85; box-sizing: border-box; }}
.sq-p em.v {{ color: #fff; border-color: #888; }}
.sq-b {{ display: inline-flex; align-items: center; gap: 6px; background: #1b2733; color: #fff; border-radius: 999px; padding: 3px 12px 3px 5px; font-weight: 700; font-size: 13px; }}
.sq-b em {{ font-style: normal; background: #00ff85; color: #111; border-radius: 50%; width: 18px; height: 18px; display: inline-flex; align-items: center; justify-content: center; font-size: 10.5px; font-weight: 900; }}
.mv-pos.BEN {{ background: #1b2733; }}
.aud-note {{ font-size: 12px; color: #6b7a89; font-weight: 700; white-space: nowrap; }}
.aud-r.idle {{ opacity: .75; }}
@media (max-width: 900px) {{ .lg-r {{ grid-template-columns: 34px 1fr 60px 70px; }} .lg-r > :nth-child(n+5) {{ display: none; }} }}

/* ---------- squad health, captain picker, compare ---------- */
.hl {{ background: rgba(255,255,255,.93); border: 2px solid #f0a500; border-left: 8px solid #e67e22; border-radius: 16px; padding: 12px 18px; margin: 6px 0 14px; font-family: 'Segoe UI', Tahoma, sans-serif; box-shadow: 0 4px 16px rgba(0,0,0,.07); }}
.hl-h {{ font-weight: 900; font-size: 17px; color: #7a4a00; margin-bottom: 6px; }}
.hl-row {{ display: flex; gap: 10px; padding: 6px 0; border-top: 1px solid #f3e3c0; color: #1b2733; font-size: 14.5px; }}
.hl-row:first-of-type {{ border-top: none; }}
.hl-ic {{ font-size: 18px; line-height: 1.3; }}
.hl-fix {{ color: #1e8449; font-weight: 700; font-size: 13.5px; margin-top: 2px; }}
.st-key-cap_panel {{ background: rgba(255,255,255,.9); border-radius: 18px !important; border: 2px solid #e3e8ee !important; }}
.cp-card {{ display: flex; flex-direction: column; align-items: center; text-align: center; background: #fff; border: 2px solid #e3e8ee; border-radius: 16px; padding: 12px 8px 10px; margin-bottom: 6px; min-height: 250px; font-family: 'Segoe UI', Tahoma, sans-serif; box-shadow: 0 3px 10px rgba(0,0,0,.06); }}
.cp-card.best {{ border-color: #f1c40f; background: linear-gradient(180deg, #fffbe6, #fff 60%); box-shadow: 0 6px 18px rgba(241,196,15,.30); }}
.cp-name {{ font-weight: 900; font-size: 16px; color: #1b2733; margin-top: 6px; }}
.cp-sub {{ color: #7f8c8d; font-size: 12px; }}
.cp-xp {{ font-size: 30px; font-weight: 900; color: #27ae60; line-height: 1.1; margin: 4px 0; }}
.cp-xp span {{ font-size: 13px; color: #7f8c8d; font-weight: 700; }}
.cp-tags {{ display: flex; gap: 4px; flex-wrap: wrap; justify-content: center; margin-bottom: 4px; }}
.cp-tag {{ font-size: 11px; font-weight: 800; padding: 2px 8px; border-radius: 999px; background: #eef2f7; color: #2c3e50; }}
.cp-tag.gold {{ background: #fff0b3; color: #7a5a00; }} .cp-tag.green {{ background: #e3f8ec; color: #14532d; }}
.cp-tag.blue {{ background: #e3f0ff; color: #0b4a99; }} .cp-tag.gray {{ background: #e6e9ed; color: #44525f; }}
.cp-why {{ color: #5d6d7e; font-size: 12.5px; line-height: 1.35; }}
table.cmp {{ width: 100%; border-collapse: collapse; font-family: 'Segoe UI', Tahoma, sans-serif; color: #1b2733; }}
table.cmp thead th {{ padding: 14px 8px; text-align: center; font-size: 16px; font-weight: 900; background: transparent; }}
table.cmp thead th .face {{ margin: 0 auto 6px; }} table.cmp thead th small {{ display: block; color: #7f8c8d; font-weight: 600; }}
table.cmp tbody th {{ text-align: left; padding: 9px 14px; color: #5d6d7e; font-size: 13px; text-transform: uppercase; letter-spacing: .5px; width: 26%; }}
table.cmp td {{ text-align: center; padding: 9px 8px; border-top: 1px solid #eef2f7; font-size: 16px; font-weight: 700; font-variant-numeric: tabular-nums; }}
table.cmp td.win {{ background: rgba(46,204,113,.22); color: #14532d; font-weight: 900; }}

/* ---------- season sections, clickable league rows, observer mode ---------- */
.st-key-season_nav button[aria-checked="true"], .st-key-season_nav button[aria-pressed="true"], .st-key-season_nav button[data-selected="true"] {{ background: #e74c3c !important; border-color: #e74c3c !important; }}
.st-key-season_nav button[aria-checked="true"] p, .st-key-season_nav button[aria-pressed="true"] p, .st-key-season_nav button[data-selected="true"] p {{ color: #fff !important; }}
.st-key-season_nav button p {{ font-size: 15px; font-weight: 800; }}
.st-key-lg_rows {{ gap: 6px !important; }}
[class*="st-key-card_lg_"] [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
[class*="st-key-card_lg_"] .lg-r {{ transition: all .15s ease; }}
[class*="st-key-card_lg_"]:hover .lg-r {{ border-color: #e74c3c; box-shadow: 0 6px 18px rgba(231,76,60,.22); transform: translateY(-1px); }}
.obs-note {{ background: rgba(255,244,214,.95); border: 2px solid #f0a500; border-radius: 14px; padding: 10px 16px; color: #5c4300; font-size: 15px; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.obs-h {{ display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; background: rgba(15,20,25,.95); border: 2px solid #00ff85; border-radius: 16px; padding: 12px 20px; margin: 10px 0 14px; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.obs-n {{ color: #fff; font-size: 24px; font-weight: 900; }} .obs-t {{ color: #00ff85; font-size: 14px; font-weight: 700; margin-left: 10px; }}
.obs-s {{ color: #cfd8e3; font-size: 14px; }} .obs-s b {{ color: #fff; }}

/* ---------- What-if: visual player picker, change list, chart ---------- */
.st-key-wi_edit {{ background: rgba(255,255,255,.95); border: 1px solid #e3e8ee; border-radius: 20px; padding: 16px 18px 14px; box-shadow: 0 6px 20px rgba(0,0,0,.07); }}
.st-key-wi_mode {{ margin-bottom: 8px; }}
.st-key-wi_mode button p {{ font-size: 15px; font-weight: 800; }}
.st-key-wi_mode button[aria-checked="true"], .st-key-wi_mode button[aria-pressed="true"], .st-key-wi_mode button[data-selected="true"] {{ background: #1b2733 !important; border-color: #1b2733 !important; }}
.st-key-wi_mode button[aria-checked="true"] p, .st-key-wi_mode button[aria-pressed="true"] p, .st-key-wi_mode button[data-selected="true"] p {{ color: #00ff85 !important; }}
.wp-step {{ display: flex; align-items: center; gap: 10px; font-weight: 900; font-size: 16px; color: #1b2733; margin: 10px 0 8px; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.wp-step b {{ width: 26px; height: 26px; border-radius: 50%; background: linear-gradient(135deg, #e74c3c, #ff7b6b); color: #fff; display: inline-flex; align-items: center; justify-content: center; font-size: 13px; box-shadow: 0 3px 8px rgba(231,76,60,.35); }}
.wp-step i {{ font-style: normal; font-weight: 600; font-size: 12.5px; color: #6b7a89; }}
.wp {{ pointer-events: none; position: relative; display: flex; flex-direction: column; align-items: center; gap: 2px; text-align: center; background: #fff; border: 2px solid #e3e8ee; border-radius: 16px; padding: 10px 4px 9px; box-shadow: 0 2px 8px rgba(0,0,0,.05); transition: all .15s ease; box-sizing: border-box; width: 100%; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.wp .face {{ width: 62px; height: 62px; border-color: #fff; box-shadow: 0 3px 10px rgba(0,0,0,.18); }}
.wp-n {{ font-weight: 900; font-size: 14px; color: #1b2733; line-height: 1.15; margin-top: 4px; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.wp-m {{ font-size: 11px; font-weight: 700; color: #6b7a89; white-space: nowrap; max-width: 100%; overflow: hidden; text-overflow: ellipsis; }}
.wp-pts {{ margin-top: 3px; font-size: 12px; font-weight: 900; border-radius: 999px; padding: 1px 10px; background: #eef2f7; color: #44525f; }}
.wp-pts.hi {{ background: #27ae60; color: #fff; }} .wp-pts.lo {{ background: #fdecea; color: #a93226; }}
.wp-c {{ position: absolute; top: 6px; right: 8px; min-width: 20px; height: 20px; border-radius: 50%; background: #111; color: #00ff85; font-weight: 900; font-size: 11px; display: flex; align-items: center; justify-content: center; border: 2px solid #00ff85; box-sizing: border-box; }}
.wp-c.v {{ color: #fff; border-color: #888; }}
.wp-ok {{ position: absolute; top: 6px; left: 8px; width: 20px; height: 20px; border-radius: 50%; color: #fff; font-weight: 900; font-size: 12px; display: none; align-items: center; justify-content: center; }}
[class*="st-key-card_wp_"] {{ position: relative; }}
[class*="st-key-card_wp_"]:hover .wp {{ border-color: #b2bec3; transform: translateY(-2px); box-shadow: 0 8px 18px rgba(0,0,0,.13); }}
.wp.on {{ transform: translateY(-2px); }} .wp.on .wp-ok {{ display: flex; }}
.wp.red.on {{ border-color: #e74c3c; background: linear-gradient(#fff, #fdecea); box-shadow: 0 8px 20px rgba(231,76,60,.28); }} .wp.red .wp-ok {{ background: #e74c3c; }}
.wp.green.on {{ border-color: #27ae60; background: linear-gradient(#fff, #e8f8ef); box-shadow: 0 8px 20px rgba(39,174,96,.28); }} .wp.green .wp-ok {{ background: #27ae60; }}
.wp.gold.on {{ border-color: #f1c40f; background: linear-gradient(#fff, #fff4d6); box-shadow: 0 8px 20px rgba(241,196,15,.35); }} .wp.gold .wp-ok {{ background: #e1a800; }}
.wp.bench {{ background: #f6f8fb; }}
[class*="st-key-wp_grid"] [data-testid="stHorizontalBlock"] {{ flex-wrap: nowrap !important; gap: 8px !important; margin-bottom: 8px; }}
[class*="st-key-wp_grid"] [data-testid="stColumn"] {{ min-width: 0 !important; flex: 1 1 0 !important; width: auto !important; }}
.wp-prev {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin: 10px 0 6px; }}
.wp-prev .mv-out, .wp-prev .mv-in {{ flex: 1 1 200px; }}
.wp-prev .face {{ width: 46px; height: 46px; border-width: 2px; }}
.wp-hint {{ font-size: 13px; color: #6b7a89; font-weight: 600; margin: 2px 0 6px; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.wp-pp {{ display: inline-flex; align-items: center; gap: 7px; border-radius: 999px; padding: 3px 12px 3px 4px; font-weight: 800; font-size: 14px; border: 1px solid transparent; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.wp-pp .face {{ width: 28px; height: 28px; border-width: 1px; }}
.wp-pp.out {{ background: #fdecea; border-color: #f5b7b1; color: #922b21; }} .wp-pp.in {{ background: #e8f8ef; border-color: #a9dfbf; color: #14532d; }}
.wp-pp.cap {{ background: #fff4d6; border-color: #f1c40f; color: #7a5a00; }} .wp-pp.sit {{ background: #eef2f7; border-color: #d5dbe3; color: #44525f; }}
.wp-chg {{ flex: 1 1 200px; display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }}
.wp-chg .ar {{ color: #e74c3c; font-weight: 900; }}
.wp-kind {{ font-size: 11px; font-weight: 900; letter-spacing: .8px; color: #6b7a89; text-transform: uppercase; }}
.ch-h {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; flex-wrap: wrap; }}
.ch-pill {{ border-radius: 999px; padding: 4px 14px; font-weight: 900; font-size: 15px; color: #fff; font-family: 'Segoe UI', Tahoma, sans-serif; background: #636e72; }}
.ch-pill.pos {{ background: linear-gradient(135deg, #1e8449, #2ecc71); }} .ch-pill.neg {{ background: linear-gradient(135deg, #c0392b, #ff7b6b); }}
.ch-leg {{ display: flex; gap: 14px; font-size: 12.5px; color: #6b7a89; font-weight: 700; margin: 2px 0 2px; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.ch-leg i {{ display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 5px; vertical-align: -1px; }}


/* ---------- list cards (phone-friendly replacement for tables) ---------- */
.mlist {{ display: flex; flex-direction: column; gap: 10px; margin: 6px 0 14px; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.mcard {{ background: rgba(255,255,255,.94); border: 1px solid #e3e8ee; border-left: 6px solid #b2bec3; border-radius: 16px; padding: 11px 14px 12px; box-shadow: 0 3px 12px rgba(0,0,0,.07); }}
.mcard.me {{ border-left-color: #27ae60; background: linear-gradient(90deg, rgba(46,204,113,.20), rgba(255,255,255,.94) 65%); }}
.mcard.ai {{ border-left-color: #3498db; background: linear-gradient(90deg, rgba(52,152,219,.18), rgba(255,255,255,.94) 65%); }}
.mt {{ font-weight: 800; font-size: 16px; color: #1b2733; margin-bottom: 7px; overflow-wrap: anywhere; }}
.mg {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(92px, 1fr)); gap: 6px 10px; }}
.mk .ml {{ font-size: 10.5px; font-weight: 800; letter-spacing: .6px; text-transform: uppercase; color: #6b7a89; }}
.mk .mv {{ font-size: 15px; font-weight: 800; color: #1b2733; font-variant-numeric: tabular-nums; }}
.mk .mv.pos {{ color: #1e8449; }} .mk .mv.neg {{ color: #c0392b; }}

/* ---------- the screenshot import hero ---------- */
.st-key-shot_hero {{ background: linear-gradient(135deg, #e74c3c 0%, #ff7b6b 55%, #ffb199 100%); border-radius: 22px; padding: 20px 22px 16px;
  box-shadow: 0 10px 28px rgba(231,76,60,.28); margin: 4px 0 18px; }}
.st-key-shot_hero, .st-key-shot_hero p, .st-key-shot_hero label {{ color: #fff; }}
.shot-h {{ font-family: 'Segoe UI', Tahoma, sans-serif; color: #fff; }}
.shot-h .t {{ font-size: 28px; font-weight: 900; line-height: 1.15; }} .shot-h .s {{ font-size: 15px; opacity: .95; margin: 4px 0 10px; }}
.shot-steps {{ display: flex; gap: 8px; flex-wrap: wrap; margin: 2px 0 12px; }}
.shot-steps span {{ background: rgba(255,255,255,.22); border: 1px solid rgba(255,255,255,.4); border-radius: 999px; padding: 4px 12px; font-size: 13px; font-weight: 800; color: #fff; }}
.st-key-shot_hero [data-testid="stFileUploaderDropzone"] {{ background: rgba(255,255,255,.96); border: 3px dashed #e74c3c; border-radius: 18px; padding: 26px 18px; }}
.st-key-shot_hero [data-testid="stFileUploaderDropzone"] * {{ color: #1b2733 !important; }}
.st-key-shot_result {{ background: rgba(255,255,255,.96); border-radius: 18px; padding: 14px 14px 8px; margin-top: 10px; }}
.st-key-shot_result, .st-key-shot_result p, .st-key-shot_result label {{ color: #1b2733; }}

/* ---------- Beat the AI: dark charts, leaderboard, player rows ---------- */
.chart-card {{ background: linear-gradient(145deg, #0b1220 0%, #121c33 55%, #1a2748 100%); border: 1px solid rgba(255,255,255,.08); border-radius: 22px; padding: 16px 18px 10px;
  box-shadow: 0 12px 32px rgba(8,14,30,.35); margin: 8px 0 14px; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.chart-card .ch-t {{ color: #f1f5ff; font-size: 18px; font-weight: 800; }} .chart-card .ch-s {{ color: #8b9ab8; font-size: 13px; margin-top: 1px; }}
.chart-card .lgds {{ display: flex; gap: 8px 18px; flex-wrap: wrap; margin: 8px 0 4px; }}
.chart-card .lgd {{ color: #dbe5fb; font-size: 13.5px; font-weight: 700; display: inline-flex; align-items: center; gap: 7px; }}
.chart-card .lgd i {{ width: 11px; height: 11px; border-radius: 50%; display: inline-block; }}
.csvg {{ width: 100%; height: auto; display: block; }}
.csvg .cg {{ stroke: rgba(255,255,255,.09); stroke-width: 1; stroke-dasharray: 3 5; }}
.csvg .cy, .csvg .cx {{ fill: #8b9ab8; font: 600 12.5px 'Segoe UI', sans-serif; }}
.csvg .cv {{ fill: #0b1220; font: 800 13px 'Segoe UI', sans-serif; }} .csvg .cv2 {{ fill: #e6edf7; font: 800 13px 'Segoe UI', sans-serif; }}

.lb {{ display: flex; flex-direction: column; gap: 9px; margin: 6px 0 12px; font-family: 'Segoe UI', Tahoma, sans-serif; }}
.lb-r {{ display: grid; grid-template-columns: 40px 1fr auto; align-items: center; gap: 12px; background: rgba(255,255,255,.95); border: 1px solid #e3e8ee; border-radius: 16px;
  padding: 10px 14px; box-shadow: 0 3px 12px rgba(0,0,0,.06); }}
.lb-r.ai {{ border-color: #bfe3f7; background: linear-gradient(90deg, rgba(76,201,240,.18), rgba(255,255,255,.95) 60%); }}
.lb-r.me {{ border-color: #ffc7cf; background: linear-gradient(90deg, rgba(255,107,129,.18), rgba(255,255,255,.95) 60%); }}
.lb-rk {{ width: 36px; height: 36px; border-radius: 50%; background: #eef2f7; color: #34495e; font-weight: 900; display: flex; align-items: center; justify-content: center; font-size: 16px; }}
.lb-r.ai .lb-rk {{ background: #4cc9f0; color: #06223a; }} .lb-r.me .lb-rk {{ background: #ff6b81; color: #fff; }}
.lb-n {{ font-weight: 800; font-size: 16px; color: #1b2733; overflow-wrap: anywhere; }}
.lb-bar {{ height: 7px; border-radius: 4px; background: #e8edf3; margin-top: 6px; overflow: hidden; }} .lb-bar > div {{ height: 100%; border-radius: 4px; background: linear-gradient(90deg, #8fa3b8, #b8c6d6); }}
.lb-r.ai .lb-bar > div {{ background: linear-gradient(90deg, #4cc9f0, #3a8dde); }} .lb-r.me .lb-bar > div {{ background: linear-gradient(90deg, #ff6b81, #ff9a6b); }}
.lb-t {{ text-align: right; }} .lb-t b {{ font-size: 24px; font-weight: 900; color: #1b2733; font-variant-numeric: tabular-nums; line-height: 1; }}
.lb-t span {{ display: block; font-size: 11.5px; color: #6b7a89; font-weight: 700; margin-top: 2px; }}
.aiv {{ border-radius: 16px; padding: 12px 16px; font: 800 15.5px 'Segoe UI', sans-serif; margin: 4px 0 10px; color: #fff; }}
.aiv.win {{ background: linear-gradient(90deg, #1e8449, #2ecc71); }} .aiv.lose {{ background: linear-gradient(90deg, #2d6cdf, #4cc9f0); }} .aiv.tie {{ background: linear-gradient(90deg, #7f8c8d, #b2bec3); }}

.prows {{ display: flex; flex-direction: column; gap: 8px; margin: 6px 0 12px; }}
.prow {{ pointer-events: none; display: grid; grid-template-columns: 52px 1fr auto; align-items: center; gap: 12px; background: rgba(255,255,255,.95); border: 1px solid #e3e8ee;
  border-left: 5px solid #2ecc71; border-radius: 16px; padding: 8px 14px 8px 10px; box-shadow: 0 3px 10px rgba(0,0,0,.06); font-family: 'Segoe UI', Tahoma, sans-serif; transition: all .15s ease; }}
.prow.bench {{ border-left-color: #b2bec3; background: rgba(245,247,250,.95); }} .prow.sub {{ border-left-color: #3498db; }} .prow.out {{ border-left-color: #e74c3c; }}
.prow .face {{ width: 46px; height: 46px; }}
.prow .pn {{ font-weight: 800; font-size: 16px; color: #1b2733; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
.prow .pb {{ font-size: 10.5px; font-weight: 900; background: #1b2733; color: #fff; border-radius: 999px; padding: 1px 7px; }} .prow .pb.v {{ background: #6b7a89; }}
.prow .pb.g {{ background: #27ae60; }} .prow .pb.r {{ background: #e74c3c; }}
.prow .ps {{ font-size: 12.5px; color: #6b7a89; margin-top: 1px; }} .prow .ps b {{ color: #34495e; }}
.prow .pv {{ text-align: right; }} .prow .pv b {{ font-size: 24px; font-weight: 900; color: #1b2733; font-variant-numeric: tabular-nums; line-height: 1; }}
.prow .pv.hi b {{ color: #1e8449; }} .prow .pv.neg b {{ color: #c0392b; }} .prow .pv span {{ display: block; font-size: 11.5px; color: #6b7a89; font-weight: 700; }}
[class*="st-key-card_prow_"] {{ position: relative; gap: 0 !important; }}
[class*="st-key-card_prow_"]:hover .prow {{ border-color: #e74c3c; box-shadow: 0 6px 18px rgba(231,76,60,.22); transform: translateY(-1px); }}
.prows-h {{ font: 800 11.5px 'Segoe UI', sans-serif; letter-spacing: .8px; text-transform: uppercase; color: #6b7a89; margin: 10px 2px 2px; }}

.mv-card {{ background: rgba(255,255,255,.95); border: 1px solid #e3e8ee; border-left: 6px solid #4cc9f0; border-radius: 18px; padding: 12px 16px 10px; margin: 0 0 12px; box-shadow: 0 4px 14px rgba(0,0,0,.07); font-family: 'Segoe UI', Tahoma, sans-serif; }}
.mv-card.plan {{ border-left-color: #fbbf24; border-style: dashed; border-left-style: solid; }}
.mv-h {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 17px; color: #1b2733; }} .mv-h b {{ font-weight: 900; font-size: 20px; }}
.mv-bits {{ color: #6b7a89; font-size: 13.5px; font-weight: 700; }}
.mv-plan {{ background: #fff4d6; color: #8a5a00; border-radius: 999px; padding: 2px 10px; font-size: 11.5px; font-weight: 800; }}
.mv-chip {{ background: linear-gradient(90deg, #f0a500, #ffcc4d); color: #3b2a00; border-radius: 999px; padding: 2px 10px; font-weight: 900; }}
.mv-hit {{ color: #c0392b; font-weight: 900; }}
.mv-k {{ font: 800 11.5px 'Segoe UI', sans-serif; letter-spacing: .8px; text-transform: uppercase; color: #6b7a89; margin: 10px 0 4px; }}
.mv-l {{ background: #f4f7fb; border-radius: 12px; padding: 7px 12px; margin: 4px 0; font-size: 14.5px; color: #1b2733; }}


/* ---------- transfer market: header, sort pills, position tabs, club picker ---------- */
.mk-head {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 2px 0 10px; }}
.mk-head .t {{ font: 900 24px 'Segoe UI', sans-serif; color: #1b2733; letter-spacing: -.3px; }}
.mk-head .bank {{ background: #0d1b2a; color: #9fb3c8; border-radius: 999px; padding: 7px 16px; font: 700 13px 'Segoe UI', sans-serif; }}
.mk-head .bank b {{ color: #00ff85; font-size: 16px; margin-left: 4px; }}
.mk-head .bank.neg b {{ color: #ff6b81; }}
.pwarn {{ margin-top: 4px; font: 800 10.5px 'Segoe UI', sans-serif; color: #ffb454; text-align: center; }}

[data-testid="stButtonGroup"] [role="radiogroup"] {{ gap: 6px !important; background: transparent !important; border: 0 !important; padding: 0 !important; flex-wrap: wrap; }}
[data-testid="stButtonGroup"] button[role="radio"] {{ border-radius: 999px !important; font-weight: 700 !important; transition: all .15s ease; border: 1px solid rgba(27,39,51,.14) !important; background: rgba(255,255,255,.85) !important; color: #31455a !important; padding: 6px 14px !important; min-height: 36px; box-shadow: none; }}
[data-testid="stButtonGroup"] button[role="radio"] p {{ color: inherit !important; font-weight: 700; }}
[data-testid="stButtonGroup"] button[role="radio"]:hover {{ border-color: #00c46a !important; transform: translateY(-1px); box-shadow: 0 4px 12px rgba(0,0,0,.08); }}
[data-testid="stButtonGroup"] button[role="radio"][aria-checked="true"] {{ background: linear-gradient(135deg, #0d1b2a, #1f3a56) !important; color: #00ff85 !important; border-color: #0d1b2a !important; box-shadow: 0 4px 14px rgba(13,27,42,.28); }}
[class*="st-key-sortbar_"] {{ background: rgba(255,255,255,.55); border: 1px solid rgba(27,39,51,.08); border-radius: 18px; padding: 8px 12px; margin: 4px 0 10px; backdrop-filter: blur(6px); }}
[class*="st-key-sortbar_"] [data-testid="stHorizontalBlock"] {{ align-items: center; }}
.stApp [data-testid="stTextInput"] input {{ border-radius: 999px !important; padding-left: 16px !important; border: 1px solid rgba(27,39,51,.14) !important; background: rgba(255,255,255,.85) !important; }}
.stApp [data-testid="stPopover"] > div > button {{ border-radius: 999px !important; font-weight: 800 !important; border: 1px solid rgba(27,39,51,.14) !important; background: rgba(255,255,255,.85) !important; min-height: 42px; }}
.stApp [data-testid="stPopover"] > div > button:hover {{ border-color: #00c46a !important; }}

.club-h {{ font: 900 16px 'Segoe UI', sans-serif; color: #1b2733; }} .club-h span {{ display: block; font: 600 12px 'Segoe UI', sans-serif; color: #6b7a89; margin-top: 2px; }}
.club-tile {{ pointer-events: none; display: flex; flex-direction: column; align-items: center; gap: 2px; padding: 10px 4px 8px; border-radius: 14px; border: 2px solid transparent; background: #f4f7fb; transition: all .15s ease; text-align: center; }}
.club-tile img {{ width: 38px; height: 38px; object-fit: contain; margin-bottom: 2px; }}
.club-tile b {{ font: 900 12.5px 'Segoe UI', sans-serif; color: #1b2733; letter-spacing: .4px; }}
.club-tile span {{ font: 600 10px 'Segoe UI', sans-serif; color: #6b7a89; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }}
[class*="st-key-card_club_"]:hover .club-tile {{ background: #e8f9f0; border-color: #7be3b0; transform: translateY(-2px); }}
.club-tile.on {{ background: linear-gradient(135deg, #0d1b2a, #1f3a56); border-color: #00ff85; box-shadow: 0 6px 16px rgba(13,27,42,.3); }}
.club-tile.on b {{ color: #00ff85; }} .club-tile.on span {{ color: #9fb3c8; }}

/* ---------- small screens ---------- */
@media (max-width: 700px) {{ {_SMALL} }}
</style>
"""

PITCH_LINES = ("<div class='pitch-lines'><div class='pl-half'></div><div class='pl-circle'></div>"
               "<div class='pl-box'></div><div class='pl-goal'></div></div>")


# Dark mode: invert the whole page, then turn images/avatars back so photos and shirts keep their real colours.
DARK_CSS = """
<style>
.stApp { filter: invert(0.92) hue-rotate(180deg); }
.stApp img, .stApp svg image, .stApp [data-testid="stImage"], .stApp .shirt, .stApp video, .stApp .chart-card { filter: invert(1) hue-rotate(180deg); }
</style>
"""


# "Phone mode": the small-screen rules applied whatever the real screen width is, plus bigger tap targets and tighter tiles.
PHONE_CSS = "<style>" + _SMALL + """
.tiles { grid-template-columns: repeat(2, 1fr) !important; gap: 8px !important; } .tile { padding: 9px 12px; } .tile .tv { font-size: 22px; } .tile .tl { font-size: 10.5px; }
.stButton button { min-height: 46px; } .sec-h { flex-wrap: wrap; }
.shot-h .t { font-size: 22px; } .shot-h .s { font-size: 13.5px; }
.st-key-shot_hero { padding: 12px 8px 8px; border-radius: 18px; } .st-key-shot_result { padding: 10px 4px 6px; }
.st-key-shot_hero [data-testid="stFileUploaderDropzone"] { padding: 18px 10px; }
[data-testid="stHorizontalBlock"] { flex-wrap: wrap !important; }
[data-testid="stColumn"] { min-width: 45% !important; }
</style>"""
