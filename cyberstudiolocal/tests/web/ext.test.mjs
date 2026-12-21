// 内容扩展的导航与子页面（Node 内置测试运行器；由 tests/unit/test_web.py 调用）
import test from 'node:test';
import assert from 'node:assert/strict';
import {extDocs, extHref, extIn, extRoute} from '../../src/cyberstudio/web/js/ext.js';

const hand = {name: 'hand', title: '手', workspace: 'lab', nav: {tag: 'H', label: '翻方块', note: ''}, page: '/ext/hand/hand.js', style: '/ext/hand/hand.css', docs: ['hand-doc']};
const arm = {name: 'arm', title: '臂', workspace: 'pipeline', nav: {tag: 'A', label: '抓取', note: ''}, page: '/ext/arm/arm.js', style: '/ext/arm/arm.css', docs: []};
const broken = {name: 'lost', title: 'lost', error: 'ModuleNotFoundError: …'};
const list = [hand, arm, broken];

test('地址落在扩展上才交给扩展，其余留给工作区自己', () => {
  assert.deepEqual(extRoute(list, ['lab', 'hand']), {ext: hand, rest: []});
  assert.deepEqual(extRoute(list, ['lab', 'hand', 's2', 'x']), {ext: hand, rest: ['s2', 'x']});
  assert.equal(extRoute(list, ['lab', 'T0']), null, '标准任务照旧由仿真实验页处理');
  assert.equal(extRoute(list, ['lab']), null);
  assert.equal(extRoute(list, []), null);
  assert.equal(extRoute(list, ['pipeline', 'hand']), null, '放在别的工作区下的不算');
});

test('加载失败的扩展：不进导航，但按名字能认出来，好说明原因', () => {
  assert.deepEqual(extRoute(list, ['lab', 'lost']), {ext: broken, rest: []});
  assert.deepEqual(extIn(list, 'lab'), [hand]);
  assert.deepEqual(extDocs(list), ['hand-doc']);
});

test('没有扩展、列表没取到时，什么也不多出来', () => {
  for (const none of [[], undefined, null]) {
    assert.equal(extRoute(none, ['lab', 'hand']), null);
    assert.deepEqual(extIn(none, 'lab'), []);
    assert.deepEqual(extDocs(none), []);
  }
});

test('入口的链接就是 #<工作区>/<名字>', () => {
  assert.equal(extHref(hand), '#lab/hand');
  assert.equal(extHref({workspace: 'lab', name: 'a b'}), '#lab/a%20b');
});
