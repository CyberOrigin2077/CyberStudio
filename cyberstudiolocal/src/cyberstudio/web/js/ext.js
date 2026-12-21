/* 内容扩展：内容提供方带来的页面。面板不认识任何具体的扩展，导航与子页面都按 GET /api/ext 的结果生成。
   每一项：{name, title, workspace, nav: {tag, label, note}, page, style, docs: [文档名]}；加载失败的只有 {name, title, error}。
   这里是纯函数，不碰页面（tests/web/ext.test.mjs）。 */

/** 地址落在哪个扩展上：#<工作区>/<扩展名>/…。加载失败的不知道在哪个工作区，只按名字认，好让页面说明原因。不是扩展的地址返回 null */
export function extRoute(list, parts) {
  const ext = (list || []).find(e => e.name === parts[1] && (e.error || e.workspace === parts[0]));
  return ext ? {ext, rest: parts.slice(2)} : null;
}

/** 一个工作区里要列出的扩展（加载失败的不列） */
export const extIn = (list, workspace) => (list || []).filter(e => !e.error && e.workspace === workspace);

export const extHref = e => `#${encodeURIComponent(e.workspace)}/${encodeURIComponent(e.name)}`;

/** 扩展带来的文档名（旧链接 #docs/<名字> 的白名单要算上它们） */
export const extDocs = list => (list || []).flatMap(e => e.docs || []);
