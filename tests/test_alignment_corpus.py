"""An alignment oracle must state an outcome, not merely accept any result."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'tools' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


alignment = tool('check_alignment')
consumer = tool('observation_consumer')


class CorpusOracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = json.loads((ROOT / alignment.CORPUS).read_bytes())
        cls.report = consumer.run(ROOT, 'enterprise', ROOT / alignment.CORPUS)

    def verify_changed(self, corpus):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'corpus.json'
            raw = json.dumps(corpus).encode('utf-8')
            path.write_bytes(raw)
            report = copy.deepcopy(self.report)
            report['corpus_sha256'] = hashlib.sha256(raw).hexdigest()
            alignment.verify_report(report, ROOT, 'enterprise', 0, path)

    def test_empty_or_partial_oracles_are_not_vacuous_success(self):
        for expected in ({}, {'result': 'true'}, {'reasons': []}, {'error': False},
                         {'error': 1}, {'error': True, 'result': 'true'},
                         {'result': 'true', 'reasons': [], 'extra': True}, None, []):
            with self.subTest(expected=expected):
                corpus = copy.deepcopy(self.corpus)
                corpus['cases'][0]['expected'] = expected
                with self.assertRaises(ValueError):
                    self.verify_changed(corpus)

    def test_malformed_corpus_structure_has_value_error(self):
        for field, value in (('base', None), ('base', []), ('cases', []), ('cases', [None])):
            with self.subTest(field=field, value=value):
                corpus = copy.deepcopy(self.corpus)
                corpus[field] = value
                with self.assertRaises(ValueError):
                    self.verify_changed(corpus)
        for field in ('expected', 'changes', 'expression', 'at'):
            with self.subTest(missing=field):
                corpus = copy.deepcopy(self.corpus)
                del corpus['cases'][0][field]
                with self.assertRaises(ValueError):
                    self.verify_changed(corpus)

    def test_case_identity_is_nonempty_and_changes_are_objects(self):
        for field, value in (('id', ''), ('id', ' '), ('changes', []), ('changes', None)):
            with self.subTest(field=field, value=value):
                corpus = copy.deepcopy(self.corpus)
                corpus['cases'][0][field] = value
                with self.assertRaises(ValueError):
                    self.verify_changed(corpus)


if __name__ == '__main__':
    unittest.main()
