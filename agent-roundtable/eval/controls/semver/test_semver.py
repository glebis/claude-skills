import unittest

from semver import ReleaseError, Version, bump, parse_version


class TestSemver(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_version("1.20.3"), Version(1, 20, 3))
        self.assertEqual(str(parse_version(" 0.1.0\n")), "0.1.0")

    def test_rejects_other_forms(self):
        for bad in ("1.2", "v1.2.3", "1.2.3-rc1", "", "a.b.c"):
            with self.assertRaises(ReleaseError):
                parse_version(bad)

    def test_bump(self):
        v = Version(1, 9, 9)
        self.assertEqual(bump(v, "patch"), Version(1, 9, 10))
        self.assertEqual(bump(v, "minor"), Version(1, 10, 0))
        self.assertEqual(bump(v, "major"), Version(2, 0, 0))
        with self.assertRaises(ReleaseError):
            bump(v, "huge")


if __name__ == "__main__":
    unittest.main()
