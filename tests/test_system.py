"""Readiness for a real factory (sales plan, phase 1): company profile on every form,
daily backups with a second copy outside the data folder and a restore test, stronger
passwords with expiry, and the network server's host list."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fixture  # noqa: E402,F401
from mm import seed  # noqa: E402
from mm.db import connect  # noqa: E402
from mm.util import MMError  # noqa: E402


def err(test, fn, no):
    with test.assertRaises(MMError) as x:
        fn()
    test.assertEqual(x.exception.msg_no, no, str(x.exception))


class Company(unittest.TestCase):
    def test_profile_prints_on_forms_instead_of_the_fixed_name(self):
        from mm import forms
        from sec import company
        c = connect(":memory:")
        seed.seed(c)
        po = c.execute("SELECT ebeln FROM po_header ORDER BY ebeln LIMIT 1").fetchone()[0]
        self.assertIn(company.get(c)["name"], forms.render(c, "PO", po))
        company.save(c, {"name": "Delta Tiles S.A.E.", "address": "10th of Ramadan City",
                         "tax_reg": "555-444-333", "phone": "+20 15 000 000"}, "ADMIN")
        html = forms.render(c, "PO", po)
        self.assertIn("Delta Tiles S.A.E.", html)
        self.assertIn("10th of Ramadan City", html)
        self.assertIn("Tax registration 555-444-333", html)
        self.assertNotIn("100-200-300", html)
        self.assertEqual(company.name(c), "Delta Tiles S.A.E.")
        err(self, lambda: company.save(c, {"name": "  "}, "ADMIN"), "003")
        err(self, lambda: company.save(c, {"email": "no-at-sign"}, "ADMIN"), "004")
        self.assertTrue(c.execute("SELECT 1 FROM audit_log WHERE object='COMPANY'").fetchone())


class Backups(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="nerp_bk_")
        self.other = tempfile.mkdtemp(prefix="nerp_copy_")
        self.c = connect(os.path.join(self.dir, "mm.db"))
        seed.seed(self.c)

    def tearDown(self):
        self.c.close()
        shutil.rmtree(self.dir, ignore_errors=True)
        shutil.rmtree(self.other, ignore_errors=True)

    def test_backup_is_checked_copied_and_restore_tested(self):
        from sec import backups
        c = self.c
        self.assertTrue(backups.due(c))
        st = backups.status(c)
        self.assertEqual([x["light"] for x in st["checks"]], ["red", "red", "yellow"])
        backups.save_settings(c, {"copy_dir": self.other, "keep": "5"}, "ADMIN")
        res = backups.run(c, "ADMIN", "MANUAL")
        self.assertTrue(res["ok"], res["message"])
        self.assertGreater(res["tables"], 100)
        self.assertTrue(os.path.exists(res["copy"]))
        self.assertFalse(backups.due(c))
        name = backups.files(c)[0]["name"]
        self.assertTrue(backups.files(c)[0]["copied"])
        t = backups.restore_test(c, name, "ADMIN")
        self.assertTrue(t["ok"], t["message"])
        self.assertEqual(t["tables"], res["tables"])
        self.assertEqual([x["light"] for x in backups.status(c)["checks"]], ["green", "green", "green"])
        err(self, lambda: backups.restore_test(c, "../mm.db", "ADMIN"), "017")

    def test_second_folder_must_exist_and_be_outside_the_data_folder(self):
        from sec import backups
        err(self, lambda: backups.save_settings(self.c, {"copy_dir": "relative\\path"}, "ADMIN"), "011")
        err(self, lambda: backups.save_settings(self.c, {"copy_dir": os.path.join(self.other, "nope")}, "ADMIN"), "012")
        err(self, lambda: backups.save_settings(self.c, {"copy_dir": self.dir}, "ADMIN"), "013")
        err(self, lambda: backups.save_settings(self.c, {"keep": "1"}, "ADMIN"), "015")

    def test_damaged_backup_fails_the_restore_test(self):
        from sec import backups
        res = backups.run(self.c, "ADMIN", "MANUAL")
        with open(res["file"], "r+b") as f:
            f.seek(4096)
            f.write(b"\x00garbage" * 2000)
        t = backups.restore_test(self.c, os.path.basename(res["file"]), "ADMIN")
        self.assertFalse(t["ok"])
        self.assertEqual(backups.status(self.c)["checks"][2]["light"], "red")


class Passwords(unittest.TestCase):
    def test_policy_and_expiry(self):
        from sec import users
        c = connect(":memory:")
        seed.seed(c)
        err(self, lambda: users.change_password(c, "SALES1", "sales1", "Sales1Sales1"), "183")
        err(self, lambda: users.change_password(c, "SALES1", "sales1", "aaa1111aa1"), "184")
        users.change_password(c, "SALES1", "sales1", "Kiln2026pass")
        tok, must = users.login(c, "SALES1", "Kiln2026pass")
        self.assertFalse(must)
        c.execute("UPDATE usr SET pw_changed='2026-01-01 08:00:00' WHERE bname='SALES1'")
        tok, must = users.login(c, "SALES1", "Kiln2026pass")
        self.assertTrue(must)                       # older than 90 days -> must change now
        self.assertTrue(users.must_change(c, "SALES1"))
        users.change_password(c, "SALES1", "Kiln2026pass", "Glaze2027line")
        self.assertFalse(users.must_change(c, "SALES1"))


class ServerMode(unittest.TestCase):
    def test_host_list_has_local_names_and_extra_names(self):
        import run
        hosts = run.server_hosts(8443, "erp.factory.local, 10.0.0.5")
        self.assertIn("localhost:8443", hosts)
        self.assertIn("erp.factory.local:8443", hosts)
        self.assertIn("10.0.0.5:8443", hosts)


if __name__ == "__main__":
    unittest.main()
