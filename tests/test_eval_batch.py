"""Batch ratings must map to displayed unrated questions without losing prior work."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from contribmatch.eval.label import batch_questions, label_batch


class BatchLabelTests(unittest.TestCase):
    def test_36_ratings_accumulate_across_lines_then_finish(self):
        with tempfile.TemporaryDirectory() as directory:
            path=self.fixture(Path(directory)); data=json.loads(path.read_text(encoding='utf-8'))
            template=data['profiles'][0]['candidates'][1]
            data['profiles'][0]['candidates']=[dict(template,id=n,title=f'Task {n}') for n in range(36)]
            path.write_text(json.dumps(data),encoding='utf-8'); original=path.read_bytes()
            answers=iter(['1']*26+['0 0 0 0 0 0 0 0 0 0','yes'])
            prompts=[]
            def answer(prompt):
                prompts.append(prompt)
                self.assertEqual(path.read_bytes(),original)
                return next(answers)
            with patch('builtins.input',side_effect=answer),contextlib.redirect_stdout(io.StringIO()):
                label_batch(path,'dev')
            self.assertIn('10 remaining ratings (26/36 collected',prompts[26])
            self.assertTrue(prompts[27].startswith('Save these ratings?'))
            self.assertEqual(len(prompts),28)
            saved=json.loads(path.read_text(encoding='utf-8'))['profiles'][0]['candidates']
            self.assertEqual([item['label'] for item in saved],[1]*26+[0]*10)

    def test_excess_or_invalid_lines_preserve_already_collected_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path=self.fixture(Path(directory))
            with patch('builtins.input',side_effect=['0','1 2','bad','2','yes']),contextlib.redirect_stdout(io.StringIO()) as output:
                label_batch(path,'dev')
            saved=json.loads(path.read_text(encoding='utf-8'))['profiles'][0]['candidates']
            self.assertEqual([item['label'] for item in saved],[3,0,2])
            self.assertIn('Too many values',output.getvalue())
            self.assertIn('Collected 2/2',output.getvalue())

    def fixture(self, root):
        path = root/'judgments.json'
        data = {'profiles':[{'split':'dev','skills':'Python testing','candidates':[
            {'id':1,'label':3,'title':'Already rated','judgment':{'source':'human','rater_id':'prior'}},
            {'id':2,'label':None,'title':'New bug','body':'Full issue END\x1b[31m',
             'url':'https://github.com/a/b/issues/2','source_ranks':{'hidden-method':7}},
            {'id':3,'label':None,'title':'Another bug','body':'Full second issue',
             'url':'https://github.com/a/b/issues/3'}]},
            {'split':'held_out','skills':'Rust','candidates':[{'id':4,'label':None}]}]}
        path.write_text(json.dumps(data),encoding='utf-8')
        return path

    def test_display_order_save_assistance_backup_and_existing_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); path=self.fixture(root); original=path.read_bytes()
            output=io.StringIO()
            def answer(prompt):
                self.assertEqual(path.read_bytes(),original)
                if prompt.startswith('Enter'):
                    self.assertIn('QUESTION 2',output.getvalue())
                    self.assertIn('Full second issue',output.getvalue())
                    return '0, 2'
                self.assertIn('1: 0 | Python testing | New bug',output.getvalue())
                return 'yes'
            with patch('builtins.input',side_effect=answer),contextlib.redirect_stdout(output):
                label_batch(path,'dev',rater_id='author',assisted=True)
            data=json.loads(path.read_text(encoding='utf-8')); items=data['profiles'][0]['candidates']
            self.assertEqual([item['label'] for item in items],[3,0,2])
            self.assertEqual(items[0]['judgment'],{'source':'human','rater_id':'prior'})
            self.assertEqual(items[1]['judgment']['source'],'human_ai_assisted')
            self.assertIsNone(data['profiles'][1]['candidates'][0]['label'])
            self.assertEqual(next(root.glob('judgments.pre-batch-*.json')).read_bytes(),original)
            self.assertNotIn('hidden-method',output.getvalue())
            self.assertNotIn('\x1b',output.getvalue())

    def test_invalid_counts_values_and_confirmation_do_not_write(self):
        for answers in [['2','q'],['2 4','q'],['23','q'],['2 1','no'],[EOFError],['2 1',KeyboardInterrupt]]:
            with self.subTest(answers=answers),tempfile.TemporaryDirectory() as directory:
                root=Path(directory); path=self.fixture(root); original=path.read_bytes()
                with patch('builtins.input',side_effect=answers),contextlib.redirect_stdout(io.StringIO()):
                    label_batch(path,'dev')
                self.assertEqual(path.read_bytes(),original)
                self.assertEqual(list(root.glob('*.pre-batch-*.json')),[])

    def test_edit_and_skip_resume_only_remaining_questions(self):
        with tempfile.TemporaryDirectory() as directory:
            path=self.fixture(Path(directory))
            with patch('builtins.input',side_effect=['0 0','edit','s 1','yes']),contextlib.redirect_stdout(io.StringIO()):
                label_batch(path,'dev')
            data=json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual([x['label'] for x in data['profiles'][0]['candidates']],[3,None,1])
            self.assertEqual(data['profiles'][0]['candidates'][2]['judgment']['source'],'human')
            questions,pairs=batch_questions(data,'dev')
            self.assertEqual(len(pairs),1)
            self.assertIn('QUESTION 1\nProfile: Python testing\nNew bug',questions)
            self.assertNotIn('Another bug',questions)

    def test_changed_file_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); path=self.fixture(root)
            changed=path.read_text(encoding='utf-8')+'\n'
            def answer(prompt):
                if prompt.startswith('Enter'): return '2 1'
                path.write_text(changed,encoding='utf-8')
                return 'yes'
            with patch('builtins.input',side_effect=answer),contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(RuntimeError,'Judgments changed'):
                    label_batch(path,'dev')
            self.assertEqual(path.read_text(encoding='utf-8'),changed)
            self.assertFalse(list(root.glob('*.pre-batch-*.json')))

    def test_all_skipped_or_completed_does_not_write(self):
        with tempfile.TemporaryDirectory() as directory:
            path=self.fixture(Path(directory)); original=path.read_bytes()
            with patch('builtins.input',side_effect=['s s','yes']),contextlib.redirect_stdout(io.StringIO()):
                label_batch(path,'dev')
            self.assertEqual(path.read_bytes(),original)
            data=json.loads(original)
            for item in data['profiles'][0]['candidates']: item['label']=2
            path.write_text(json.dumps(data),encoding='utf-8'); original=path.read_bytes()
            with patch('builtins.input',side_effect=AssertionError('No prompt expected')),contextlib.redirect_stdout(io.StringIO()):
                label_batch(path,'dev')
            self.assertEqual(path.read_bytes(),original)
