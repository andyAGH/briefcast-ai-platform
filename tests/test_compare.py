import unittest

from briefcast.ranking.similarity import group


class ClusteringTests(unittest.TestCase):
    def test_average_linkage(self):
        scores = [[1, 0.8, 0.1], [0.8, 1, 0.4], [0.1, 0.4, 1]]
        self.assertEqual(group(range(3), scores, 0.3), [[0, 1], [2]])
        self.assertEqual(group(range(3), scores, 0.2), [[0, 1, 2]])

    def test_quiet(self):
        self.assertEqual(group([], [], 0.2), [])
