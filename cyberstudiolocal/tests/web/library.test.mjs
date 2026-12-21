// 资产库页的纯函数：一份资产的要点，有什么说什么。
import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.document ??= {querySelector: () => null, querySelectorAll: () => []};
const {facts} = await import('../../src/cyberstudio/web/js/pages/library.js');

test('资产的要点：登记时写了什么就说什么，没有的不补', () => {
  assert.deepEqual(facts({summary: {joints: 20, fingers: ['thumb', 'index'], hand_length_mm: 181}, runs: 2}),
    ['20 个关节', '2 根手指', '手长 181 毫米', '2 次运行用过']);
  assert.deepEqual(facts({summary: {hand: 'left', joints: 21, tendons: 21}}), ['左手', '21 个关节', '绳驱', '还没有用过']);
  assert.deepEqual(facts({summary: {hand: 'right', joints: 16, tendons: 0}}), ['右手', '16 个关节', '还没有用过']);
  assert.deepEqual(facts({summary: {title: '一段录像'}, runs: 0}), ['还没有用过']);
  assert.deepEqual(facts({}), ['还没有用过']);
});
