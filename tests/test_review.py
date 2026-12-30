import unittest

from briefcast.editorial.review import validate


class ReviewTests(unittest.TestCase):
    def test_history(self):
        def check(ids):
            validate(
                dict(held="prior", episodes=[dict(ids=ids, title="a", why="b", check="c")]), 5, [1]
            )

        check([0, 2])
        for ids in ([0, 1], [2, 2], [0, 5], [False, 3], [2]):
            with self.assertRaises(ValueError):
                check(ids)

    def test_quiet_day(self):
        validate(dict(episodes=[], held="No updates"), 3, [0, 1, 2])
