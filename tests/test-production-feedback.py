#!/usr/bin/env python3
"""Régressions production : chronos, dépassements, dates et syntaxe."""
import ast
from pathlib import Path
import re
import secrets
import subprocess
import time
import unittest

root = Path(__file__).resolve().parent.parent
source = (root / "tableau.py").read_text(encoding="utf-8")
tree = ast.parse(source)
names = {"return_public", "return_text", "return_duration", "return_apply",
         "overlay_default_layout", "overlay_validate_layout", "overlay_validate"}
selected = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
ns = {"time": time, "re": re, "secrets": secrets}
exec(compile(ast.Module(body=selected, type_ignores=[]), "tableau.py", "exec"), ns)
apply = ns["return_apply"]
public = ns["return_public"]

def state():
    return dict(display="d", control="c", title="Spectacle", current=-1, running=False,
                started=None, total=30, sequence=0, message="", priority="normal",
                revision=0, sequences=[
                    dict(id="0123456789abcdef", title="A", notes="", duration=10),
                    dict(id="abcdef0123456789", title="B", notes="", duration=20)])

def action(s, now, action, **data):
    return apply(s, dict(action=action, revision=s["revision"], **data), now=now)

def assignment(name):
    return next(n.value for n in tree.body if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == name for t in n.targets))

def literals(expr):
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        return literals(expr.left) + literals(expr.right)
    if isinstance(expr, ast.Name):
        return literals(assignment(expr.id))
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute):
        return literals(expr.func.value)
    return ""

class ProductionTests(unittest.TestCase):
    def test_elapsed_adjustments_and_overruns(self):
        s = state()
        action(s, 100, "start")
        self.assertEqual(public(s, now=105)["elapsed_total"], 5)
        action(s, 112, "adjust", target="sequence", delta=10)
        self.assertEqual(s["sequence_overruns"]["0123456789abcdef"], 2)
        self.assertEqual(s["sequence_adjustments"]["0123456789abcdef"], 10)
        action(s, 114, "pause")
        self.assertEqual(public(s, now=200)["elapsed_total"], 14)
        action(s, 201, "start")
        action(s, 203, "next")
        self.assertEqual(public(s, now=203)["elapsed_total"], 16)
        self.assertEqual(s["sequence_overruns"]["0123456789abcdef"], 2)
        self.assertEqual(s["sequence"], 20)
        action(s, 204, "reset")
        self.assertEqual(public(s, now=205)["elapsed_total"], 0)
        self.assertEqual(s["sequence_adjustments"], {})
        self.assertEqual(s["sequence_overruns"], {})

    def test_reorder_keeps_active_and_adjustments(self):
        s = state()
        action(s, 100, "start")
        action(s, 104, "adjust", target="sequence", delta=10)
        action(s, 105, "configure", title="Spectacle",
               sequences=list(reversed(s["sequences"])))
        self.assertEqual(s["current"], 1)
        self.assertEqual(s["sequence"], 15)
        self.assertEqual(s["sequence_adjustments"]["0123456789abcdef"], 10)

    def test_portrait_image_geometry(self):
        reader = ast.parse((root / "ecran.py").read_text(encoding="utf-8"))
        func = next(n for n in reader.body if isinstance(n, ast.FunctionDef) and n.name == "image_fit_rect")
        scope = {}
        exec(compile(ast.Module(body=[func], type_ignores=[]), "ecran.py", "exec"), scope)
        fit = scope["image_fit_rect"]
        self.assertEqual(fit(1080, 1920, 1080, 1920), (0, 0, 1080, 1920))
        self.assertEqual(fit(1920, 1080, 1080, 1920), (0, 656, 1080, 608))
        self.assertEqual(fit(1080, 1920, 1920, 1080), (656, 0, 608, 1080))
        self.assertEqual(fit(1080, 1920, 0, 1920), (0, 0, 0, 0))

    def test_javascript_syntax(self):
        for name in ("RETURN_MANAGER", "RETURN_SCREEN", "OVERLAY_MANAGER",
                     "OVERLAY_OUTPUT", "MONITOR_PAGE", "NDI_MONITOR_PAGE"):
            content = literals(assignment(name))
            scripts = re.findall(r"<script(?: [^>]*)?>(.*?)</script>", content, re.S)
            self.assertTrue(scripts, name)
            for script in scripts:
                subprocess.run(["node", "--check"], input=script, text=True, check=True)

if __name__ == "__main__":
    unittest.main()
