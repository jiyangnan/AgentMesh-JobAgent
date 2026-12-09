"""A job title is not salary evidence, even if it includes 薪/万/元/K."""
import json
import shutil
import subprocess

import pytest

from jobagent.platforms.liepin.parser import parse_liepin_job
from jobagent.platforms.liepin.selectors import build_liepin_snapshot_script


def extract_card(title, salary):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js is required to execute the offline DOM extractor')
    lines = [title, '【深圳-南山区】', salary, '3-5年', '统招本科', '万科科技有限公司']
    harness = r'''
      const title = TITLE, text = LINES.filter(Boolean).join('\n');
      const link = {innerText: title, getAttribute: () => '/a/80624827.shtml', closest: () => card};
      const card = {innerText:text, tagName:'DIV', getAttribute:()=>null, querySelector:()=>link};
      global.location = {href:'https://www.liepin.com/zhaopin/?key=产品经理', origin:'https://www.liepin.com'};
      global.document = {title:'深圳招聘', body:{innerText:text}, querySelector:()=>null,
        querySelectorAll:selector => selector.startsWith('[data-job-id]') || selector.startsWith('.jobCardPcContainer') ? [card] : []};
      global.window = {getComputedStyle:()=>({display:'block',visibility:'visible',opacity:1})};
    '''.replace('TITLE', json.dumps(title, ensure_ascii=False)).replace('LINES', json.dumps(lines, ensure_ascii=False))
    result = subprocess.run([node, '-e', harness+'console.log('+build_liepin_snapshot_script()+');'],
                            check=True, capture_output=True, text=True)
    cards = json.loads(result.stdout)['cards']
    assert len(cards) == 1
    return parse_liepin_job(cards[0])


@pytest.mark.parametrize('title', [
    '硬件产品经理（AI）base深圳--智能硬件+薪资open',  # observed on real cloud list
    'SDK产品经理', '高薪产品经理', '元宇宙产品经理', '万象产品经理',
])
@pytest.mark.parametrize('salary', ['30-60k·15薪', '', '面议'])
def test_title_words_never_become_salary(title, salary):
    job = extract_card(title, salary)
    assert job.name == title
    assert job.salary == salary
    assert job.company == '万科科技有限公司'


@pytest.mark.parametrize('salary', ['25-50k', '1.5-2.5万', '30-50万/年', '300-500元/天', '10k-20k', '薪资面议'])
def test_existing_salary_formats_are_preserved(salary):
    assert extract_card('产品经理', salary).salary == salary
