import copy
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sports_live as s

class Live(unittest.TestCase):
    def setUp(self):
        self.state=s.new_state()
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"]=[{"id":"","name":"Joueur A","number":7,"position":"DC","starter":True}]
        s.mutate(self.state,{"action":"save_teams","teams":teams,"roster_revision":0})
        self.pid=self.state["teams"][0]["players"][0]["id"]
    def action(self,action,**kw): s.mutate(self.state,{"action":action,**kw})
    def test_seven_duel_and_dedicated_graphic(self):
        teams=copy.deepcopy(self.state["teams"])
        teams[1]["players"]=[{"id":"","name":"Gardien B","number":12,"position":"GB","starter":True}]
        self.action("save_teams",teams=teams,roster_revision=1)
        keeper=self.state["teams"][1]["players"][0]["id"]
        s.mutate(self.state,{"action":"seven_stat","team":0,"player":self.pid,"key":"scored","delta":1},operator=True)
        s.mutate(self.state,{"action":"seven_stat","team":1,"player":keeper,"key":"saved","delta":1},operator=True)
        self.action("seven_prepare",team=0,shooter=self.pid,keeper=keeper,portrait_mode="photos_or_avatar")
        graphic=self.state["seven"]["preview"]["graphic"]
        self.assertEqual(graphic["kind"],"seven")
        self.assertEqual(graphic["players"][0]["player"]["seven_stats"]["scored"],1)
        self.assertEqual(graphic["players"][1]["player"]["seven_stats"]["saved"],1)
        self.assertIsNone(s.view(self.state,"display")["graphic"])
        self.assertIsNone(s.view(self.state,"seven")["graphic"])
        self.assertIsNone(self.state["preview"])
        # Live and prepared duel stats update for the selected players only.
        self.state["seven"]["graphic"]=copy.deepcopy(graphic)
        revision=self.state["seven"]["revision"]
        s.mutate(self.state,{"action":"seven_stat","team":0,"player":self.pid,"key":"missed","delta":1},operator=True)
        self.assertEqual(self.state["seven"]["preview"]["graphic"]["players"][0]["player"]["seven_stats"]["missed"],1)
        self.assertEqual(s.view(self.state,"seven")["graphic"]["players"][0]["player"]["seven_stats"]["missed"],1)
        self.assertEqual(self.state["seven"]["revision"],revision+1)
        self.assertEqual(s.view(self.state,"seven")["graphic"]["players"][1]["player"]["seven_stats"]["saved"],1)
        with self.assertRaises(PermissionError):
            s.mutate(self.state,{"action":"seven_prepare"},operator=True)
        with self.assertRaises(ValueError):
            self.action("seven_prepare",team=0,shooter=self.pid,keeper=self.pid)
        self.action("seven_default",camera=2)
        self.assertEqual(s.view(self.state,"admin")["seven"]["default_camera"],2)
        self.action("reset_stats")
        self.assertEqual(self.state["teams"][0]["players"][0]["seven_stats"]["scored"],0)
    def test_shot_buttons_do_not_reuse_goal_court_class(self):
        html=(Path(__file__).resolve().parents[1]/"sports-live.html").read_text()
        self.assertIn("node('div','shot-group shot-'+result)",html)
        self.assertIn(".shot-group.shot-miss .shot-main",html)
        self.assertNotIn("node('div','shot-group '+result)",html)
    def test_obs_output_background(self):
        # The root canvas, body and stage all need to be transparent.
        html=(Path(__file__).resolve().parents[1]/"sports-live.html").read_text()
        self.assertRegex(html,r"html,body\{[^}]*background:transparent")
        self.assertIn("html.admin,html.operator{background:#10151d}",html)
        self.assertRegex(html,r"html\.output,body\.output\{[^}]*background:transparent")
        self.assertRegex(html,r"\.stage\.output-stage\{[^}]*background:transparent")
        self.assertIn("document.documentElement.classList.add(mode);",html)
        self.assertIn("if(!graphic)return;",html)
    def test_player_portraits(self):
        image="data:image/webp;base64,UklGRjYAAABXRUJQVlA4ICoAAACQAQCdASoQABAAAUAmJaACdLoAA5gA/u/9w/8Q50OdDmYz/uNbc/WIAAA="
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"][0]["photo"]=image
        teams[0]["players"].append({"id":"","name":"Joueur B","number":9,"position":"AG","starter":True})
        self.action("save_teams",teams=teams,roster_revision=1)
        self.assertEqual(self.state["teams"][0]["players"][0]["photo"],image)
        self.assertNotIn("photo",s.view(self.state,"operator")["teams"][0]["players"][0])
        for kind in ("roster","formation","stats"):
            for mode in s.PORTRAIT_MODES:
                self.action("prepare",team=0,kind=kind,player=self.pid,portrait_mode=mode)
                graphic=self.state["preview"]["graphic"]
                self.assertEqual(graphic["portrait_mode"],mode)
                player=graphic["player"] if kind=="stats" else graphic["players"][0]
                self.assertEqual(player.get("photo"),image if mode in ("photos","photos_or_avatar") else None)
                if kind!="stats": self.assertNotIn("photo",graphic["players"][1])
        self.action("prepare",team=0,kind="stats",player=self.pid,portrait_mode="photos")
        ident=self.state["preview"]["id"]
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"][0].pop("photo")
        self.action("save_teams",teams=teams,roster_revision=2)
        self.assertEqual(self.state["teams"][0]["players"][0]["photo"],image)
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"][0]["photo"]=""
        self.action("save_teams",teams=teams,roster_revision=3)
        self.action("publish",id=ident)
        self.assertEqual(s.view(self.state,"display")["graphic"]["player"]["photo"],image)
        self.action("prepare",team=0,kind="stats",player=self.pid,portrait_mode="photos_or_avatar")
        self.action("publish",id=self.state["preview"]["id"])
        self.assertNotIn("photo",s.view(self.state,"display")["graphic"]["player"])
        with self.assertRaises(ValueError): self.action("prepare",team=0,kind="roster",portrait_mode="invalid")
        for invalid in ("https://example.com/image.jpg","data:image/svg+xml;base64,abc","data:image/webp;base64,!!!!","data:image/webp;base64,"+"A"*16000):
            with self.assertRaises(ValueError): s.clean_photo(invalid)
    def test_staff_referees_and_player_comparison(self):
        image="data:image/webp;base64,UklGRjYAAABXRUJQVlA4ICoAAACQAQCdASoQABAAAUAmJaACdLoAA5gA/u/9w/8Q50OdDmYz/uNbc/WIAAA="
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"][0]["birth_date"]="2000-12-22"
        teams[0]["staff"]=[{"name":"Coach A","role":"Entraîneur principal","photo":image}]
        teams[1]["players"]=[{"id":"","name":"Joueur B","number":8,"position":"AG","starter":True}]
        refs=[{"name":"Arbitre A","role":"Arbitre","photo":image},{"name":"Arbitre B","role":"Arbitre"}]
        self.action("save_teams",teams=teams,referees=refs,roster_revision=1)
        self.assertEqual(self.state["teams"][0]["coach"],"Coach A")
        for kind in ("staff","referees"):
            self.action("prepare",kind=kind,team=0,portrait_mode="photos")
            preview=self.state["preview"]
            self.assertEqual(preview["graphic"]["people"][0]["photo"],image)
            self.action("publish",id=preview["id"],duration=5)
            self.assertEqual(s.view(self.state,"display")["graphic"]["kind"],kind)
            self.action("prepare",kind=kind,team=0,portrait_mode="none")
            self.assertNotIn("photo",self.state["preview"]["graphic"]["people"][0])
        self.assertEqual(s.age_at("2000-12-22",s.date(2026,12,21)),25)
        self.assertEqual(s.age_at("2000-12-22",s.date(2026,12,22)),26)
        for kind in ("roster","formation","stats"):
            self.action("prepare",kind=kind,team=0,player=self.pid,show_age=True)
            graphic=self.state["preview"]["graphic"]
            p=graphic["player"] if kind=="stats" else graphic["players"][0]
            self.assertEqual(p["age"],s.age_at("2000-12-22"))
            self.assertNotIn("birth_date",p)
        away=self.state["teams"][1]["players"][0]["id"]
        self.action("shot",team=0,player=self.pid,result="goal",delta=1)
        self.action("prepare",kind="comparison",home_player=self.pid,away_player=away,show_age=True)
        preview=copy.deepcopy(self.state["preview"])
        self.assertEqual(preview["graphic"]["players"][0]["player"]["stats"]["goals"],1)
        self.assertNotIn("age",preview["graphic"]["players"][1]["player"])
        self.action("shot",team=0,player=self.pid,result="goal",delta=1)
        self.action("publish",id=preview["id"])
        displayed=s.view(self.state,"display")["graphic"]
        self.assertEqual(displayed["players"][0]["player"]["stats"]["goals"],2)
        self.assertEqual(displayed["players"][1],preview["graphic"]["players"][1])
        operator=s.view(self.state,"operator")
        self.assertNotIn("referees",operator)
        self.assertEqual(operator["teams"][0]["staff"][0]["name"],"Coach A")
        self.assertNotIn("photo",operator["teams"][0]["staff"][0])
        self.assertNotIn("birth_date",operator["teams"][0]["players"][0])
        with self.assertRaises(ValueError): self.action("prepare",kind="comparison",home_player=away,away_player=self.pid)
        for bad in ["2026-02-31","9999-12-01","01/01/2000"]:
            with self.assertRaises(ValueError): s.birth_date(bad)
    def test_legacy_staff_migration(self):
        self.state["teams"][0].pop("staff")
        self.state["teams"][0]["coach"]="Ancien coach"
        self.state.pop("referees")
        self.state["teams"][0]["players"][0].pop("birth_date")
        s.match_defaults(self.state)
        self.assertEqual(self.state["teams"][0]["staff"][0]["name"],"Ancien coach")
        self.assertEqual(self.state["referees"],[])
        self.assertEqual(self.state["teams"][0]["players"][0]["birth_date"],"")
    def test_optional_height_and_officials(self):
        image="data:image/webp;base64,UklGRjYAAABXRUJQVlA4ICoAAACQAQCdASoQABAAAUAmJaACdLoAA5gA/u/9w/8Q50OdDmYz/uNbc/WIAAA="
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"][0]["height_cm"]=192
        teams[1]["players"]=[{"id":"","name":"Joueur B","number":8,"position":"AG","starter":True}]
        officials=[{"name":"Officiel A","role":"Chronométreur","photo":image},
                   {"name":"Officiel B","role":"Secrétaire"},
                   {"name":"Officiel C","role":"Police de terrain"}]
        self.action("save_teams",teams=teams,officials=officials,roster_revision=1)
        self.assertEqual(self.state["teams"][0]["players"][0]["height_cm"],192)
        self.assertIsNone(self.state["teams"][1]["players"][0]["height_cm"])
        self.assertIn("officials",s.view(self.state,"admin"))
        self.assertNotIn("officials",s.view(self.state,"operator"))
        self.action("prepare",kind="officials",portrait_mode="photos")
        graphic=copy.deepcopy(self.state["preview"]["graphic"])
        self.assertEqual([p["role"] for p in graphic["people"]],["Chronométreur","Secrétaire","Police de terrain"])
        self.assertEqual(graphic["people"][0]["photo"],image)
        self.assertNotIn("photo",graphic["people"][1])
        self.assertIsNone(s.view(self.state,"display")["graphic"])
        self.action("publish",id=self.state["preview"]["id"],duration=5)
        self.assertEqual(s.view(self.state,"display")["graphic"],graphic)
        self.action("prepare",kind="officials",portrait_mode="none")
        self.assertNotIn("photo",self.state["preview"]["graphic"]["people"][0])
        for kind in ("roster","formation","stats"):
            for show in (True,False):
                self.action("prepare",kind=kind,team=0,player=self.pid,show_height=show)
                graphic=self.state["preview"]["graphic"]
                p=graphic["player"] if kind=="stats" else graphic["players"][0]
                self.assertEqual(p.get("height_cm"),192 if show else None)
        self.action("prepare",kind="comparison",home_player=self.pid,away_player=self.state["teams"][1]["players"][0]["id"])
        players=self.state["preview"]["graphic"]["players"]
        self.assertEqual(players[0]["player"]["height_cm"],192)
        self.assertNotIn("height_cm",players[1]["player"])
        with self.assertRaises(ValueError): self.action("prepare",kind="roster",team=0,show_height="true")
        for value in (True,49,251,1.92,"192",[]):
            with self.assertRaises(ValueError): s.height_cm(value)
        # Old clients omit these fields; preserve saved information.
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"][0].pop("height_cm")
        self.action("save_teams",teams=teams,roster_revision=2)
        self.assertEqual(self.state["teams"][0]["players"][0]["height_cm"],192)
        self.assertEqual(len(self.state["officials"]),3)
        with self.assertRaises(ValueError): self.action("save_teams",teams=teams,officials=officials*5,roster_revision=3)
        teams=copy.deepcopy(self.state["teams"]);teams[0]["players"][0]["height_cm"]=None
        self.action("save_teams",teams=teams,officials=[],roster_revision=3)
        self.assertIsNone(self.state["teams"][0]["players"][0]["height_cm"])
        with self.assertRaises(ValueError): self.action("prepare",kind="officials")
        self.state.pop("officials");self.state["teams"][0]["players"][0].pop("height_cm")
        s.match_defaults(self.state)
        self.assertEqual(self.state["officials"],[])
        self.assertIsNone(self.state["teams"][0]["players"][0]["height_cm"])
    def test_optional_weight_and_existing_height(self):
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"][0].update(weight_kg=82.5,height_cm=172)
        teams[1]["players"]=[{"id":"","name":"Joueur B","number":8,"position":"GB","starter":True}]
        self.action("save_teams",teams=teams,roster_revision=1)
        p=self.state["teams"][0]["players"][0]
        self.assertEqual(p["weight_kg"],82.5)
        self.assertEqual(p["height_cm"],172)
        self.assertIsNone(self.state["teams"][1]["players"][0]["weight_kg"])
        self.assertNotIn("weight_kg",s.view(self.state,"operator")["teams"][0]["players"][0])
        for kind in ("roster","formation","stats","comparison"):
            for show in (True,False,None):
                data=dict(kind=kind,team=0,player=self.pid,home_player=self.pid,away_player=self.state["teams"][1]["players"][0]["id"],show_height=False)
                if show is not None: data["show_weight"]=show
                self.action("prepare",**data)
                graphic=self.state["preview"]["graphic"]
                shown=graphic["player"] if kind=="stats" else graphic["players"][0]["player"] if kind=="comparison" else graphic["players"][0]
                self.assertEqual(shown.get("weight_kg"),82.5 if show else None)
                self.assertNotIn("height_cm",shown)
        with self.assertRaises(ValueError): self.action("prepare",kind="roster",team=0,show_weight="true")
        for value in (True,0,501,float("nan"),float("inf"),82.55,"82.5",[]):
            with self.assertRaises(ValueError): s.weight_kg(value)
        # Existing clients and old state files remain compatible.
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"][0].pop("weight_kg")
        self.action("save_teams",teams=teams,roster_revision=2)
        self.assertEqual(self.state["teams"][0]["players"][0]["weight_kg"],82.5)
        self.action("reset_stats")
        self.assertEqual(self.state["teams"][0]["players"][0]["weight_kg"],82.5)
        teams=copy.deepcopy(self.state["teams"]);teams[0]["players"][0]["weight_kg"]=None
        self.action("save_teams",teams=teams,roster_revision=3)
        self.assertIsNone(self.state["teams"][0]["players"][0]["weight_kg"])
        self.state["teams"][0]["players"][0].pop("weight_kg")
        s.match_defaults(self.state)
        self.assertIsNone(self.state["teams"][0]["players"][0]["weight_kg"])

    def test_seven_summary_global_and_live_preview(self):
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"].append({"id":"","name":"Joueur C","number":9,"position":"GB","starter":True})
        teams[1]["players"]=[{"id":"","name":"Joueur B","number":8,"position":"AG","starter":True}]
        self.action("save_teams",teams=teams,roster_revision=1)
        home,away=self.state["teams"]
        def op(team,pid,key,delta=1):
            s.mutate(self.state,{"action":"seven_stat","team":team,"player":pid,"key":key,"delta":delta},operator=True)
        for side,scored,missed in ((0,3,1),(1,2,3)):
            pid=self.state["teams"][side]["players"][0]["id"]
            for key,count in (("scored",scored),("missed",missed)):
                for _ in range(count): op(side,pid,key)
        # Another player and keeper counters; saved/conceded must not be added.
        op(0,home["players"][1]["id"],"saved")
        op(0,home["players"][1]["id"],"conceded")
        op(0,home["players"][1]["id"],"scored")
        # Old team counters may duplicate the individuals and are archival only.
        self.state["team_stats"][0].update(seven_scored=99,seven_missed=99)
        self.action("prepare",kind="seven_summary")
        preview=copy.deepcopy(self.state["preview"])
        self.assertEqual(preview["graphic"]["kind"],"seven_summary")
        self.assertEqual([x["collective"] for x in preview["graphic"]["teams"]],
            [{"seven_scored":4,"seven_missed":1},{"seven_scored":2,"seven_missed":3}])
        self.assertEqual(self.state["legacy_seven"][0],{"seven_scored":99,"seven_missed":99})
        with self.assertRaises(ValueError): self.action("team_stat",team=0,key="seven_scored",delta=1)
        op(0,self.pid,"scored")
        self.assertEqual(s.view(self.state,"admin")["preview"]["id"],preview["id"])
        self.action("publish",id=preview["id"],duration=5)
        self.assertEqual(s.view(self.state,"display")["graphic"]["teams"][0]["collective"]["seven_scored"],5)
        op(0,self.pid,"missed")
        self.assertEqual(s.view(self.state,"display")["graphic"]["teams"][0]["collective"]["seven_missed"],2)
        self.action("prepare",kind="seven_summary")
        self.assertEqual(self.state["preview"]["graphic"]["teams"][0]["collective"]["seven_scored"],5)
        self.action("reset_stats")
        self.action("prepare",kind="seven_summary")
        self.assertEqual([x["collective"] for x in self.state["preview"]["graphic"]["teams"]],
            [{"seven_scored":0,"seven_missed":0}]*2)

    def test_suspension_summary_global_and_live_preview(self):
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"].append({"id":"","name":"Joueur C","number":8,"position":"P","starter":True})
        teams[1]["players"].append({"id":"","name":"Joueur B","number":12,"position":"GB","starter":True})
        self.action("save_teams",teams=teams,roster_revision=self.state["roster_revision"])
        home,away=self.state["teams"]
        def sanction(team,pid,delta=1):
            s.mutate(self.state,{"action":"stat","team":team,"player":pid,"key":"suspensions","delta":delta},operator=True)
        with patch.object(s.time,"time",return_value=100):
            for _ in range(2): sanction(0,self.pid)
            sanction(0,home["players"][1]["id"])
            for _ in range(3): sanction(1,away["players"][0]["id"])
            sanction(1,away["players"][0]["id"],-1)
        # All sanctions are long since completed. The recap is not based on
        # active timers or even the OCR association log.
        self.state["suspension_events"]=[[],[]]
        with patch.object(s.time,"time",return_value=1000):
            self.action("prepare",kind="suspension_summary")
            preview=copy.deepcopy(self.state["preview"])
            self.assertEqual(preview["graphic"],{"kind":"suspension_summary","teams":[
                {"name":home["name"],"color":home["color"],"suspensions":3},
                {"name":away["name"],"color":away["color"],"suspensions":2}]})
            sanction(0,self.pid,-1)
            self.action("publish",id=preview["id"],duration=5)
            self.assertEqual([x["suspensions"] for x in s.view(self.state,"display")["graphic"]["teams"]],[2,2])
            self.assertEqual(s.view(self.state,"display")["program_remaining"],5)
            self.action("prepare",kind="suspension_summary")
            self.assertEqual([x["suspensions"] for x in self.state["preview"]["graphic"]["teams"]],[2,2])
            self.action("reset_stats")
            self.action("prepare",kind="suspension_summary")
            self.assertEqual([x["suspensions"] for x in self.state["preview"]["graphic"]["teams"]],[0,0])

    def test_new_collective_recaps_and_score_snapshot(self):
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"].append({"id":"","name":"Joueur C","number":8,"position":"P","starter":True})
        teams[1]["players"].append({"id":"","name":"Joueur B","number":12,"position":"GB","starter":True})
        self.action("save_teams",teams=teams,roster_revision=self.state["roster_revision"])
        home,away=self.state["teams"]
        def op(action,**kw): s.mutate(self.state,{"action":action,**kw},operator=True)
        for side,team in enumerate((home,away)):
            for num,p in enumerate(team["players"]):
                for _ in range(2+side): op("shot",team=side,player=p["id"],result="goal",delta=1)
                op("shot",team=side,player=p["id"],result="miss",delta=1)
                op("stat",team=side,player=p["id"],key="saves",delta=1)
                for _ in range(1+num): op("stat",team=side,player=p["id"],key="steals",delta=1)
            for _ in range(3+side): op("team_stat",team=side,key="turnovers",delta=1)
        expected={
            "turnover_summary":[{"turnovers":3},{"turnovers":4}],
            "keeper_summary":[{"goals_conceded":3,"saves":2},{"goals_conceded":4,"saves":1}],
            "interception_summary":[{"steals":3},{"steals":1}],
            "shot_summary":[{"goals":4,"shots":6},{"goals":3,"shots":4}]}
        for kind,values in expected.items():
            with self.subTest(kind=kind):
                self.action("prepare",kind=kind)
                preview=copy.deepcopy(self.state["preview"])
                self.assertEqual(preview["graphic"]["kind"],kind)
                self.assertEqual([t["stats"] for t in preview["graphic"]["teams"]],values)
                self.action("publish",id=preview["id"],duration=3)
                self.assertEqual(s.view(self.state,"display")["graphic"],preview["graphic"])
        # Validated metadata, server-side OCR source, and immutable preview.
        info={"event":"Coupe de Côte-d’Or · Handball","event_date":"2026-12-22","event_time":"20:30","score_host":"CAM 1"}
        board={"cam 1":{"home":"23","away":"19","clock":"25:40","period":"2"}}
        s.mutate(self.state,{"action":"prepare","kind":"score_summary",**info,"scores":{"home":"900"}},scoreboards=board)
        preview=copy.deepcopy(self.state["preview"])
        graphic=preview["graphic"]
        self.assertEqual(graphic["event"],info["event"])
        self.assertEqual(graphic["event_date"],info["event_date"])
        self.assertEqual(graphic["event_time"],info["event_time"])
        self.assertEqual(graphic["scores"],board["cam 1"])
        self.assertEqual(s.view(self.state,"admin")["match_info"],{**info,"score_host":"cam 1"})
        board["cam 1"]["home"]="24"
        self.action("publish",id=preview["id"],duration=5)
        self.assertEqual(s.view(self.state,"display")["graphic"],graphic)
        s.mutate(self.state,{"action":"prepare","kind":"score_summary"},scoreboards=board)
        self.assertEqual(self.state["preview"]["graphic"]["scores"]["home"],"24")
        self.action("prepare",kind="score_summary")
        self.assertEqual(self.state["preview"]["graphic"]["scores"],dict.fromkeys(s.SCORE_FIELDS,"—"))
        with self.assertRaises(ValueError): self.action("prepare",kind="score_summary",event_date="2026-02-31")
        with self.assertRaises(ValueError): self.action("prepare",kind="score_summary",event_time="25:00")
        with self.assertRaises(ValueError): self.action("prepare",kind="score_summary",score_host="")
        with self.assertRaises(PermissionError):
            op("prepare",kind="score_summary",**info)
        self.assertEqual(s.template_match_info("Match","2026-12-22","CAM 1"),{"event":"Match","event_date":"2026-12-22","event_time":"","score_host":"cam 1"})
        self.action("reset_stats")
        self.action("prepare",kind="shot_summary")
        self.assertEqual([t["stats"] for t in self.state["preview"]["graphic"]["teams"]],[{"goals":0,"shots":0}]*2)
        self.assertEqual(self.state["match_info"]["event"],info["event"])

    def test_team_substitutions_cards_and_timeouts(self):
        # Upgrade existing saved match counters in place, keeping prior stats.
        self.state["team_stats"]=[{"turnovers":3,"yellow_cards":2},{"turnovers":4}]
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["staff"]=[{"name":"Coach A","role":"Entraîneur"}]
        teams[1]["players"]=[{"id":"","name":"Joueur B","number":12,"position":"GB","starter":True}]
        self.action("save_teams",teams=teams,roster_revision=1)
        staff=self.state["teams"][0]["staff"][0]["id"]
        away=self.state["teams"][1]["players"][0]["id"]
        def op(action,**kw): s.mutate(self.state,{"action":action,**kw},operator=True)
        for key in ("substitutions","timeouts"):
            for side,delta in ((0,1),(0,1),(1,1),(1,-1),(1,-1)): op("team_stat",team=side,key=key,delta=delta)
            self.assertEqual(self.state["team_stats"][0][key],2)
            self.assertEqual(self.state["team_stats"][1][key],0)
        self.assertEqual(self.state["team_stats"][0]["turnovers"],3)
        for key in s.CARD_STATS:
            with self.assertRaises(ValueError): op("team_stat",team=0,key=key,delta=1)
            if key!="yellow_cards":
                op("stat",team=0,player=self.pid,key=key,delta=1)
                op("stat",team=0,player=staff,key=key,delta=1)
            op("stat",team=1,player=away,key=key,delta=1)
            op("stat",team=1,player=away,key=key,delta=-1)
        self.assertEqual(self.state["unassigned_cards"][0]["yellow_cards"],2)
        op("assign_card",team=0,player=staff,key="yellow_cards")
        self.assertEqual(self.state["unassigned_cards"][0]["yellow_cards"],1)
        self.assertEqual(self.state["teams"][0]["staff"][0]["stats"]["yellow_cards"],1)
        with self.assertRaises(ValueError): op("stat",team=0,player=staff,key="goals",delta=1)
        with self.assertRaises(ValueError): op("shot",team=0,player=staff,result="goal",delta=1)
        with self.assertRaises(ValueError): op("stat",team=1,player=staff,key="yellow_cards",delta=1)
        self.action("prepare",kind="stats",team=0,player=staff)
        self.assertTrue(self.state["preview"]["graphic"]["staff_member"])
        self.assertEqual(self.state["preview"]["graphic"]["player"]["name"],"Coach A")
        op("stat",team=0,player=staff,key="suspensions",delta=1)
        self.assertEqual(self.state["suspension_events"][0][-1]["number"],"STAFF")
        self.action("prepare",kind="suspension_summary")
        self.assertEqual(self.state["preview"]["graphic"]["teams"][0]["suspensions"],1)
        self.action("prepare",kind="match")
        self.assertEqual(self.state["preview"]["graphic"]["teams"][0]["collective"]["substitutions"],2)
        self.assertEqual(self.state["preview"]["graphic"]["teams"][0]["stats"]["suspensions"],1)
        for kind,keys in (("substitution_summary",["substitutions"]),("card_summary",list(s.CARD_STATS)),("timeout_summary",["timeouts"])):
            self.action("prepare",kind=kind)
            preview=copy.deepcopy(self.state["preview"])
            self.assertEqual([t["stats"] for t in preview["graphic"]["teams"]],[dict.fromkeys(keys,2),dict.fromkeys(keys,0)])
            self.action("publish",id=preview["id"])
            self.assertEqual(s.view(self.state,"display")["graphic"],preview["graphic"])
        # Stable identity: renaming/reordering staff preserves server counters.
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["staff"][0]["name"]="Coach renommé"
        self.action("save_teams",teams=teams,roster_revision=2)
        self.assertEqual(self.state["teams"][0]["staff"][0]["id"],staff)
        self.assertEqual(self.state["teams"][0]["staff"][0]["stats"]["suspensions"],1)
        self.action("reset_stats")
        self.assertEqual(self.state["team_stats"],[dict.fromkeys(s.TEAM_STATS,0)]*2)
        self.assertEqual(self.state["teams"][0]["staff"][0]["stats"],dict.fromkeys(s.DISCIPLINE_STATS,0))
        self.assertEqual(self.state["unassigned_cards"],[dict.fromkeys(s.CARD_STATS,0)]*2)

    def test_timeout_limit_two_halves_and_numbered_banner(self):
        def add(side,delta=1,period="1"):
            s.mutate(self.state,{"action":"team_stat","team":side,"key":"timeouts","delta":delta},
                     operator=True,scoreboards={"table":{"period":period}})
        def current(period):
            return s.view(self.state,"operator",scoreboards={"table":{"period":period}})["timeouts"]
        with patch.object(s.time,"time",return_value=100):
            self.assertEqual(current("1")["teams"][0]["remaining"],2)
            add(0);first=s.view(self.state,"display")["sanction"]
            self.assertEqual((first["key"],first["number"],first["team"]["name"],first["half"]),("timeouts",1,self.state["teams"][0]["name"],1))
            self.assertEqual((first["remaining"],first["remaining_half"]),(2,1))
            add(0)
            self.assertEqual(current("1")["teams"][0]["remaining"],0)
            with self.assertRaises(ValueError): add(0)
            # Other team's unused first-half opportunities are not shared.
            self.assertEqual(current("1")["teams"][1]["remaining"],2)
            before=s.view(self.state,"operator",scoreboards={"table":{"period":"1"}})
            after=s.view(self.state,"operator",scoreboards={"table":{"period":"2"}})
            self.assertNotEqual(before["poll_revision"],after["poll_revision"])
            self.assertEqual(after["timeouts"]["teams"][0]["remaining"],1)
            self.assertEqual(after["timeouts"]["teams"][1]["match_remaining"],2)
            add(0,period="2")
            with self.assertRaises(ValueError): add(0,period="2")
            add(1,period="2");add(1,period="2")
            with self.assertRaises(ValueError): add(1,period="2")
            self.assertEqual([x["timeouts"] for x in self.state["team_stats"]],[3,2])
            self.assertEqual([item["graphic"]["number"] for item in self.state["sanction_queue"]],[1,2,3,1,2])
            add(1,-1,period="2")
            self.assertEqual(current("2")["teams"][1]["remaining"],1)
            self.assertEqual(len(self.state["sanction_queue"]),4)
            self.action("reset_stats")
            self.assertEqual(self.state["timeout_events"],[[],[]])
            self.assertEqual(current("1")["half"],1)

    def test_timeout_manual_period_legacy_and_independent_toggle(self):
        self.state.pop("timeout_events",None)
        self.state["team_stats"][0]["timeouts"]=1
        status=s.view(self.state,"operator")["timeouts"]
        self.assertEqual(status["teams"][0]["unknown"],1)
        self.assertEqual(status["teams"][0]["remaining"],1)
        def op(action,**values): s.mutate(self.state,{"action":action,**values},operator=True)
        op("timeout_half",mode=2)
        self.assertEqual(s.view(self.state,"operator",scoreboards={"table":{"period":"1"}})["timeouts"]["half"],2)
        with self.assertRaises(ValueError): op("timeout_half",mode=3)
        with patch.object(s.time,"time",return_value=150):
            op("team_stat",team=0,key="timeouts",delta=-1)
            op("team_stat",team=0,key="timeouts",delta=1)
            op("stat",team=0,player=self.pid,key="yellow_cards",delta=1)
            self.action("auto_sanctions",enabled=False)
            self.assertEqual(len(self.state["sanction_queue"]),1)
            self.assertEqual(s.view(self.state,"display")["sanction"]["key"],"timeouts")
            self.action("auto_timeouts",enabled=False)
            self.assertIsNone(s.view(self.state,"display")["sanction"])
            self.assertEqual(self.state["team_stats"][0]["timeouts"],1)
            op("team_stat",team=0,key="timeouts",delta=1)
            self.assertIsNone(s.view(self.state,"display")["sanction"])
            with self.assertRaises(PermissionError): op("auto_timeouts",enabled=True)
        op("timeout_half",mode="auto")
        self.assertEqual(s.view(self.state,"operator")["timeouts"]["half"],2)

    def test_timeout_one_first_two_second_and_selected_ocr(self):
        self.state["match_info"]["score_host"]="table"
        def add(period):
            s.mutate(self.state,{"action":"team_stat","team":0,"key":"timeouts","delta":1},operator=True,
                     scoreboards={"table":{"period":period},"other":{"period":"2" if period=="1" else "1"}})
        add("1");add("2");add("2")
        self.assertEqual([e["half"] for e in self.state["timeout_events"][0]],[1,2,2])
        with self.assertRaises(ValueError): add("2")
        # A stale/invalid OCR report cannot reopen a first-half quota.
        self.assertEqual(s.view(self.state,"operator",scoreboards={"table":{"period":"8"}})["timeouts"]["half"],2)

    def test_legacy_staff_identity_and_sanction_banners(self):
        self.state["teams"][0]["staff"]=[{"name":"Coach A","role":"Coach","photo":""}]
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.json";s.save(path,self.state)
            first=s.read(path);second=s.read(path)
            self.assertEqual(first["teams"][0]["staff"][0]["id"],second["teams"][0]["staff"][0]["id"])
        self.state=first
        staff=self.state["teams"][0]["staff"][0]["id"]
        self.action("prepare",kind="roster",team=0)
        self.action("publish",id=self.state["preview"]["id"])
        original=copy.deepcopy(self.state["program"]);revision=self.state["program_revision"]
        def op(pid,key,delta=1):
            s.mutate(self.state,{"action":"stat","team":0,"player":pid,"key":key,"delta":delta},operator=True)
        with patch.object(s.time,"time",return_value=100):
            op(self.pid,"suspensions")
            display=s.view(self.state,"display")
            self.assertEqual(display["graphic"],original)
            self.assertEqual(display["program_revision"],revision)
            self.assertEqual(display["sanction"]["person"]["number"],7)
            self.assertEqual(display["sanction"]["person"]["name"],"Joueur A")
            self.assertEqual(display["sanction"]["label"],"EXCLUSION 2 MIN")
            self.assertEqual(display["sanction_remaining"],5)
            self.assertEqual(s.view(self.state,"seven")["sanction"],display["sanction"])
        with patch.object(s.time,"time",return_value=101):
            op(staff,"yellow_cards")
            self.assertEqual(s.view(self.state,"display")["sanction"]["key"],"suspensions")
        with patch.object(s.time,"time",return_value=105):
            self.assertTrue(s.expire_sanctions(self.state))
            display=s.view(self.state,"display")
            self.assertEqual(display["sanction"]["person"]["name"],"Coach A")
            self.assertTrue(display["sanction"]["person"]["staff"])
            self.assertEqual(display["sanction_remaining"],5)
            self.assertEqual(display["graphic"],original)
        with patch.object(s.time,"time",return_value=110):
            self.assertTrue(s.expire_sanctions(self.state))
            self.assertIsNone(s.view(self.state,"display")["sanction"])
            self.assertEqual(s.view(self.state,"display")["graphic"],original)
            op(staff,"red_cards")
            op(staff,"red_cards",-1)
            self.assertIsNone(s.view(self.state,"display")["sanction"])
            self.action("auto_sanctions",enabled=False)
            op(self.pid,"blue_cards")
            self.assertIsNone(s.view(self.state,"display")["sanction"])
            self.assertEqual(self.state["teams"][0]["players"][0]["stats"]["blue_cards"],1)
            with self.assertRaises(PermissionError): s.mutate(self.state,{"action":"auto_sanctions","enabled":True},operator=True)

    def test_goal_banner_optional_and_independent(self):
        def shot(result="goal",delta=1):
            s.mutate(self.state,{"action":"shot","team":0,"player":self.pid,"result":result,"delta":delta},operator=True)
        with patch.object(s.time,"time",return_value=100):
            self.assertFalse(s.view(self.state,"admin")["auto_goals"])
            shot()
            self.assertIsNone(s.view(self.state,"display")["sanction"])
            self.action("auto_goals",enabled=True)
            shot("miss")
            self.assertIsNone(s.view(self.state,"display")["sanction"])
            shot()
            display=s.view(self.state,"display")
            self.assertEqual(display["sanction"]["label"],"BUT")
            self.assertEqual(display["sanction"]["person"]["number"],7)
            self.assertEqual(display["sanction"]["person"]["name"],"Joueur A")
            self.assertEqual(display["sanction"]["stats"],{"goals":2,"shots":3})
            self.assertEqual(display["sanction_remaining"],5)
            self.action("stat",team=0,player=self.pid,key="yellow_cards",delta=1)
            self.action("auto_sanctions",enabled=False)
            self.assertEqual(s.view(self.state,"display")["sanction"]["key"],"goals")
            self.action("auto_sanctions",enabled=True)
            self.action("stat",team=0,player=self.pid,key="suspensions",delta=1)
            self.action("auto_goals",enabled=False)
            self.assertEqual(s.view(self.state,"display")["sanction"]["key"],"suspensions")
        with patch.object(s.time,"time",return_value=106):
            self.assertIsNone(s.view(self.state,"display")["sanction"])
            self.action("auto_goals",enabled=True)
            shot()
            shot(delta=-1)
            self.assertIsNone(s.view(self.state,"display")["sanction"])
            self.assertEqual(self.state["teams"][0]["players"][0]["stats"]["goals"],2)
            with self.assertRaises(PermissionError):
                s.mutate(self.state,{"action":"auto_goals","enabled":False},operator=True)

    def test_queued_goal_banner_statistics_at_event(self):
        def shot(result="goal"):
            s.mutate(self.state,{"action":"shot","team":0,"player":self.pid,"result":result,"delta":1},operator=True)
        with patch.object(s.time,"time",return_value=100):
            self.action("auto_goals",enabled=True)
            shot();shot("miss");shot()
            self.assertEqual(s.view(self.state,"display")["sanction"]["stats"],{"goals":1,"shots":1})
        with patch.object(s.time,"time",return_value=105):
            self.assertEqual(s.view(self.state,"display")["sanction"]["stats"],{"goals":2,"shots":3})

    def test_match_stats_and_possession(self):
        teams=copy.deepcopy(self.state["teams"])
        teams[1]["players"]=[{"id":"","name":"Joueur B","number":8,"position":"AG","starter":True}]
        self.action("save_teams",teams=teams,roster_revision=1)
        away=self.state["teams"][1]["players"][0]["id"]
        def op(action,**kw): s.mutate(self.state,{"action":action,**kw},operator=True)
        with patch.object(s.time,"time",return_value=100):
            op("possession",team=0)
        with patch.object(s.time,"time",return_value=130):
            op("possession",team=0)  # repeat does not reset elapsed time
        with patch.object(s.time,"time",return_value=160):
            op("possession",team=1)
        with patch.object(s.time,"time",return_value=190):
            self.assertEqual(s.view(self.state,"operator")["possession"],{"seconds":[60.0,30.0],"active":1})
            op("possession",team=None)
        with patch.object(s.time,"time",return_value=240):
            self.assertEqual(s.possession_view(self.state)["seconds"],[60,30])
            op("possession_adjust",team=1,delta=-5)
            op("possession_adjust",team=0,delta=5)
            op("team_stat",team=0,key="turnovers",delta=1)
            op("seven_stat",team=1,player=away,key="scored",delta=1)
            op("seven_stat",team=1,player=away,key="missed",delta=1)
            op("seven_stat",team=0,player=self.pid,key="missed",delta=-1)
            op("stat",team=0,player=self.pid,key="goals",delta=1)
            self.action("prepare",kind="match")
            preview=copy.deepcopy(self.state["preview"])
            self.assertEqual(preview["graphic"]["teams"][0]["possession_seconds"],65)
            self.assertEqual(preview["graphic"]["teams"][1]["possession_seconds"],25)
            self.assertEqual(preview["graphic"]["teams"][0]["stats"]["goals"],1)
            self.assertEqual(preview["graphic"]["teams"][0]["collective"]["turnovers"],1)
            self.assertEqual(preview["graphic"]["teams"][1]["collective"]["seven_scored"],1)
            self.assertEqual(preview["graphic"]["teams"][1]["collective"]["seven_missed"],1)
            self.assertEqual(preview["graphic"]["teams"][0]["collective"]["seven_missed"],0)
            op("team_stat",team=0,key="turnovers",delta=1)
            self.action("publish",id=preview["id"])
            self.assertEqual(s.view(self.state,"display")["graphic"]["teams"][0]["collective"]["turnovers"],2)
        for bad in ({"action":"possession","team":2},{"action":"possession_adjust","team":0,"delta":100},{"action":"team_stat","team":1,"key":"unknown","delta":1}):
            with self.assertRaises(ValueError): s.mutate(self.state,bad,operator=True)
        self.action("reset_stats")
        self.assertEqual(s.possession_view(self.state),{"seconds":[0.0,0.0],"active":None})
        self.assertEqual(self.state["team_stats"],[dict.fromkeys(s.TEAM_STATS,0)]*2)
        self.assertEqual(s.view(self.state,"display")["graphic"]["teams"][0]["stats"]["goals"],0)
        self.assertEqual(s.view(self.state,"display")["graphic"]["teams"][0]["possession_seconds"],0)
    def test_atomic_shots(self):
        def shot(result,delta):
            s.mutate(self.state,{"action":"shot","team":0,"player":self.pid,"result":result,"delta":delta},operator=True)
        p=self.state["teams"][0]["players"][0]
        shot("goal",1);shot("miss",1);shot("goal",1)
        self.assertEqual((p["stats"]["goals"],p["stats"]["shots"]),(2,3))
        shot("miss",-1)
        self.assertEqual((p["stats"]["goals"],p["stats"]["shots"]),(2,2))
        with self.assertRaises(ValueError): shot("miss",-1)
        shot("goal",-1)
        self.assertEqual((p["stats"]["goals"],p["stats"]["shots"]),(1,1))
        self.action("prepare",kind="match")
        self.assertEqual(self.state["preview"]["graphic"]["teams"][0]["stats"]["shots"],1)
        with self.assertRaises(ValueError): shot("invalid",1)
        self.assertEqual((p["stats"]["goals"],p["stats"]["shots"]),(1,1))
    def test_match_legacy_state(self):
        self.state.pop("team_stats"); self.state.pop("possession")
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"legacy.json";s.save(p,self.state);restored=s.read(p)
        self.assertEqual(restored["team_stats"],[dict.fromkeys(s.TEAM_STATS,0)]*2)
        self.assertEqual(s.possession_view(restored),{"seconds":[0.0,0.0],"active":None})
        self.assertEqual(restored["teams"][0]["players"][0]["id"],self.pid)
    def test_preview_frozen_until_publish_when_auto_disabled(self):
        self.action("auto_stats",enabled=False)
        self.action("prepare",team=0,kind="stats",player=self.pid)
        p=self.state["preview"]["id"]
        self.assertIsNone(s.view(self.state,"display")["graphic"])
        s.mutate(self.state,{"action":"stat","team":0,"player":self.pid,"key":"goals","delta":1},operator=True)
        self.action("publish",id=p)
        self.assertEqual(s.view(self.state,"display")["graphic"]["player"]["stats"]["goals"],0)
        self.action("prepare",team=0,kind="stats",player=self.pid)
        with self.assertRaises(ValueError): self.action("publish",id=p)
        self.action("publish",id=self.state["preview"]["id"])
        self.assertEqual(s.view(self.state,"display")["graphic"]["player"]["stats"]["goals"],1)
        self.action("hide")
        self.assertIsNone(s.view(self.state,"display")["graphic"])
    def test_live_statistics_preserve_publication_and_freeze(self):
        self.assertTrue(s.view(self.state,"admin")["auto_stats"])
        teams=copy.deepcopy(self.state["teams"])
        teams[0]["players"].append({"id":"","name":"Autre","number":8,"position":"AG","starter":True})
        self.action("save_teams",teams=teams,roster_revision=1)
        other=self.state["teams"][0]["players"][1]["id"]
        def goal(pid):
            s.mutate(self.state,{"action":"shot","team":0,"player":pid,"result":"goal","delta":1},operator=True)
        self.action("prepare",team=0,kind="stats",player=self.pid)
        pid=self.state["preview"]["id"]
        with patch.object(s.time,"time",return_value=100):
            goal(self.pid)
            self.assertEqual(s.view(self.state,"admin")["preview"]["graphic"]["player"]["stats"]["goals"],1)
            self.action("publish",id=pid,duration=10)
            before=s.view(self.state,"display")
            goal(other)
            self.assertEqual(s.view(self.state,"display")["poll_revision"],before["poll_revision"])
        with patch.object(s.time,"time",return_value=102):
            goal(self.pid)
            after=s.view(self.state,"display")
            self.assertNotEqual(after["poll_revision"],before["poll_revision"])
            self.assertEqual(after["program_revision"],before["program_revision"])
            self.assertEqual(after["program_remaining"],8)
            self.assertEqual(after["graphic"]["player"]["id"],self.pid)
            self.assertEqual(after["graphic"]["player"]["stats"]["goals"],2)
            self.assertEqual(s.view(self.state,"admin")["preview"]["id"],pid)
            self.action("auto_stats",enabled=False)
            goal(self.pid)
            self.assertEqual(s.view(self.state,"display")["graphic"],after["graphic"])
            self.assertEqual(s.view(self.state,"display")["poll_revision"],after["poll_revision"])
            self.action("auto_stats",enabled=True)
            self.assertEqual(s.view(self.state,"display")["graphic"]["player"]["stats"]["goals"],3)
            self.assertEqual(s.view(self.state,"display")["program_remaining"],8)
            self.action("hide")
            goal(self.pid)
            self.assertIsNone(s.view(self.state,"display")["graphic"])
        with self.assertRaises(PermissionError):
            s.mutate(self.state,{"action":"auto_stats","enabled":False},operator=True)
        with self.assertRaises(ValueError): self.action("auto_stats",enabled="false")
        self.action("auto_stats",enabled=False)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"state.json";s.save(p,self.state)
            self.assertFalse(s.read(p)["auto_stats"])
            del self.state["auto_stats"];s.save(p,self.state)
            self.assertTrue(s.read(p)["auto_stats"])

    def test_keyboard_seven_event_and_guarded_undo(self):
        def event(key,delta=1,**extra):
            s.mutate(self.state,{"action":"seven_event","team":0,"player":self.pid,"key":key,"delta":delta,**extra},operator=True)
        event("scored");event("missed");event("saved");event("conceded")
        player=self.state["teams"][0]["players"][0]
        self.assertEqual((player["stats"]["goals"],player["stats"]["shots"],player["stats"]["saves"]),(1,2,1))
        self.assertEqual(player["seven_stats"],{"scored":1,"missed":1,"saved":1,"conceded":1})
        expected=self.state["stat_edit_revision"]
        self.action("prepare",team=0,kind="stats",player=self.pid)
        self.action("publish",id=self.state["preview"]["id"])
        self.assertEqual(self.state["stat_edit_revision"],expected)
        event("conceded",-1,expected_stat_revision=expected)
        event("saved",-1,expected_stat_revision=self.state["stat_edit_revision"])
        event("missed",-1,expected_stat_revision=self.state["stat_edit_revision"])
        event("scored",-1,expected_stat_revision=self.state["stat_edit_revision"])
        self.assertEqual((player["stats"]["goals"],player["stats"]["shots"],player["stats"]["saves"]),(0,0,0))
        self.assertTrue(all(v==0 for v in player["seven_stats"].values()))
        self.assertEqual(s.view(self.state,"display")["graphic"]["player"]["seven_stats"]["scored"],0)
        before=copy.deepcopy(self.state)
        with self.assertRaises(ValueError): event("scored",-1)
        self.assertEqual(self.state,before)
        with self.assertRaises(ValueError): event("scored",expected_stat_revision=expected)
        self.assertEqual(self.state,before)
        player["stats"]["shots"]=999
        before=copy.deepcopy(self.state)
        with self.assertRaises(ValueError): event("scored")
        self.assertEqual(self.state,before)
        # The existing raw correction does not change the general shot counter.
        self.action("seven_stat",team=0,player=self.pid,key="scored",delta=1)
        self.assertEqual(player["stats"]["shots"],999)
        self.assertEqual(player["seven_stats"]["scored"],1)
        self.assertEqual(s.view(self.state,"operator")["stat_edit_revision"],self.state["stat_edit_revision"])

    def test_comparison_seven_stats_live_and_frozen(self):
        teams=copy.deepcopy(self.state["teams"])
        teams[1]["players"]=[{"id":"","name":"Gardien B","number":12,"position":"GB","starter":True}]
        self.action("save_teams",teams=teams,roster_revision=1)
        away=self.state["teams"][1]["players"][0]["id"]
        def seven(side,pid,key):
            s.mutate(self.state,{"action":"seven_stat","team":side,"player":pid,"key":key,"delta":1},operator=True)
        seven(0,self.pid,"scored");seven(0,self.pid,"missed");seven(1,away,"saved")
        self.action("prepare",kind="comparison",home_player=self.pid,away_player=away)
        preview=self.state["preview"]["id"]
        self.assertEqual(self.state["preview"]["graphic"]["players"][0]["player"]["seven_stats"]["scored"],1)
        self.action("publish",id=preview)
        before=s.view(self.state,"display")
        seven(1,away,"conceded")
        after=s.view(self.state,"display")
        self.assertEqual(after["graphic"]["players"][1]["player"]["seven_stats"]["conceded"],1)
        self.assertEqual(after["graphic"]["players"][0],before["graphic"]["players"][0])
        self.assertNotEqual(after["stats_revision"],before["stats_revision"])
        self.assertEqual(after["program_revision"],before["program_revision"])
        self.assertEqual(s.view(self.state,"admin")["preview"]["graphic"]["players"][1]["player"]["seven_stats"]["conceded"],1)
        self.action("auto_stats",enabled=False)
        seven(0,self.pid,"scored")
        frozen=s.view(self.state,"display")
        self.assertEqual(frozen["graphic"],after["graphic"])
        self.assertEqual(frozen["stats_revision"],after["stats_revision"])
        self.action("auto_stats",enabled=True)
        self.assertEqual(s.view(self.state,"display")["graphic"]["players"][0]["player"]["seven_stats"]["scored"],2)

    def test_individual_seven_stats_snapshot_live_and_frozen(self):
        def seven(key,delta=1):
            s.mutate(self.state,{"action":"seven_stat","team":0,"player":self.pid,"key":key,"delta":delta},operator=True)
        seven("scored");seven("missed")
        self.action("prepare",team=0,kind="stats",player=self.pid)
        preview=self.state["preview"]["id"]
        self.assertEqual(self.state["preview"]["graphic"]["player"]["seven_stats"]["scored"],1)
        self.action("publish",id=preview)
        before=s.view(self.state,"display")
        seven("scored")
        after=s.view(self.state,"display")
        self.assertEqual(after["graphic"]["player"]["seven_stats"]["scored"],2)
        self.assertEqual(after["graphic"]["player"]["seven_stats"]["missed"],1)
        self.assertEqual(after["graphic"]["player"]["stats"],before["graphic"]["player"]["stats"])
        self.assertNotEqual(after["stats_revision"],before["stats_revision"])
        self.assertEqual(after["program_revision"],before["program_revision"])
        self.assertEqual(s.view(self.state,"admin")["preview"]["graphic"]["player"]["seven_stats"]["scored"],2)
        self.action("auto_stats",enabled=False)
        seven("missed")
        frozen=s.view(self.state,"display")
        self.assertEqual(frozen["graphic"]["player"]["seven_stats"],after["graphic"]["player"]["seven_stats"])
        self.assertEqual(frozen["stats_revision"],after["stats_revision"])
        self.action("auto_stats",enabled=True)
        self.assertEqual(s.view(self.state,"display")["graphic"]["player"]["seven_stats"]["missed"],2)
        self.action("hide")
        seven("scored")
        self.assertIsNone(s.view(self.state,"display")["graphic"])

    def test_live_possession_updates_without_mutation_and_expires(self):
        with patch.object(s.time,"time",return_value=100):
            self.action("possession",team=0)
            self.action("prepare",kind="match")
            self.action("publish",id=self.state["preview"]["id"],duration=10)
            before=s.view(self.state,"display")
            admin_before=s.view(self.state,"admin")
            raw=copy.deepcopy(self.state)
        with patch.object(s.time,"time",return_value=104):
            after=s.view(self.state,"display")
            self.assertEqual(after["graphic"]["teams"][0]["possession_seconds"],4)
            self.assertNotEqual(after["poll_revision"],before["poll_revision"])
            self.assertNotEqual(s.view(self.state,"admin")["poll_revision"],admin_before["poll_revision"])
            self.assertEqual(after["program_revision"],before["program_revision"])
            self.assertEqual(after["program_remaining"],6)
            self.assertEqual(self.state,raw) # polling does not write or extend the deadline
            self.action("auto_stats",enabled=False)
        with patch.object(s.time,"time",return_value=106):
            self.assertEqual(s.view(self.state,"display")["graphic"]["teams"][0]["possession_seconds"],4)
            self.action("auto_stats",enabled=True)
            self.assertEqual(s.view(self.state,"display")["graphic"]["teams"][0]["possession_seconds"],6)
        with patch.object(s.time,"time",return_value=110):
            self.assertTrue(s.expire_program(self.state))
            self.action("team_stat",team=0,key="turnovers",delta=1)
            self.assertIsNone(s.view(self.state,"display")["graphic"])

    def test_possession_recap_live_values_and_no_republication(self):
        with patch.object(s.time,"time",return_value=100):
            self.action("possession",team=0)
        with patch.object(s.time,"time",return_value=165):
            self.action("possession",team=1)
        with patch.object(s.time,"time",return_value=190):
            self.action("prepare",kind="possession_summary")
            preview=self.state["preview"]
            self.assertEqual([t["stats"]["possession_seconds"] for t in preview["graphic"]["teams"]],[65,25])
            self.action("publish",id=preview["id"],duration=10)
            before=s.view(self.state,"display")
            admin_before=s.view(self.state,"admin")
            raw=copy.deepcopy(self.state)
        with patch.object(s.time,"time",return_value=194):
            after=s.view(self.state,"display")
            self.assertEqual([t["stats"]["possession_seconds"] for t in after["graphic"]["teams"]],[65,29])
            self.assertEqual(after["program_revision"],before["program_revision"])
            self.assertNotEqual(after["stats_revision"],before["stats_revision"])
            self.assertNotEqual(s.view(self.state,"admin")["poll_revision"],admin_before["poll_revision"])
            self.assertEqual(after["program_remaining"],6)
            self.assertEqual(self.state,raw)
            self.action("possession",team=None)
        with patch.object(s.time,"time",return_value=197):
            self.assertEqual(s.view(self.state,"display")["graphic"]["teams"][1]["stats"]["possession_seconds"],29)
            self.assertEqual(s.view(self.state,"display")["program_remaining"],3)

    def test_timed_display(self):
        from unittest.mock import patch
        self.action("prepare",team=0,kind="stats",player=self.pid)
        pid=self.state["preview"]["id"]
        with patch.object(s.time,"time",return_value=100):
            for invalid in (-1,4,True,"5"):
                with self.assertRaises(ValueError): self.action("publish",id=pid,duration=invalid)
            self.action("publish",id=pid,duration=3)
            self.assertEqual(s.view(self.state,"display")["program_remaining"],3)
        with patch.object(s.time,"time",return_value=102):
            self.assertFalse(s.expire_program(self.state))
            self.action("publish",id=pid,duration=10)
        with patch.object(s.time,"time",return_value=104):
            self.assertFalse(s.expire_program(self.state))
            self.assertIsNotNone(s.view(self.state,"display")["graphic"])
        revision=self.state["program_revision"]
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"state.json";s.save(p,self.state)
            with patch.object(s.time,"time",return_value=112):
                expired=s.read(p)
                self.assertIsNone(expired["program"])
                self.assertEqual(expired["program_revision"],revision+1)
                self.assertEqual(s.read(p),expired)
        self.action("publish",id=pid,duration=0)
        self.assertFalse(s.expire_program(self.state,10000000000))
        self.assertIsNone(s.view(self.state,"display")["program_remaining"])
        self.action("publish",id=pid,duration=5)
        self.action("hide")
        self.assertIsNone(self.state["program_expires_at"])
        self.assertFalse(s.expire_program(self.state,10000000000))
    def test_operator_permissions_and_persistence(self):
        for action in ("publish","hide","prepare","reset_stats","rotate_operator","save_teams"):
            with self.assertRaises(PermissionError): s.mutate(self.state,{"action":action},operator=True)
        self.assertNotIn("display",s.view(self.state,"operator"))
        self.assertNotIn("operator",s.view(self.state,"display"))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"state.json";s.save(p,self.state);self.assertEqual(s.read(p),self.state)
        self.action("stat",team=0,player=self.pid,key="shots",delta=1)
        teams=copy.deepcopy(self.state["teams"]);teams[0]["players"][0]["name"]="Renommé"
        s.mutate(self.state,{"action":"save_teams","teams":teams,"roster_revision":1})
        self.assertEqual(self.state["teams"][0]["players"][0]["stats"]["shots"],1)
    def test_formation_and_validation(self):
        self.action("prepare",team=0,kind="formation")
        self.assertEqual(self.state["preview"]["graphic"]["players"][0]["position"],"DC")
        self.action("prepare",team=0,kind="roster")
        self.assertEqual(len(self.state["preview"]["graphic"]["players"]),1)
        teams=copy.deepcopy(self.state["teams"]);teams[0]["players"].append({"id":"","number":8,"name":"B","position":"DC","starter":True})
        with self.assertRaises(ValueError): s.mutate(self.state,{"action":"save_teams","teams":teams,"roster_revision":1})
        with self.assertRaises(ValueError): self.action("stat",team=0,player=self.pid,key="goals",delta=99)
if __name__=="__main__":unittest.main()
