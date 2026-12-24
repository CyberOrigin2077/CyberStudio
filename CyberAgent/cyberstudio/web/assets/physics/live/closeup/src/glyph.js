// A small drawing of the hand whose segments light up where the model touches the object.
const NAMES = { thumb: 'thumb', index: 'index', middle: 'middle', ring: 'ring', little: 'little' };
// Left hand seen from its back: name, x, knuckle line, segment heights, first link, lean.
const FINGERS = [['little', 8.5, 42, [9, 6.5, 6], 19, -9], ['ring', 18, 39, [12, 8.5, 7], 15, -3], ['middle', 27.7, 38, [13.5, 9.5, 7.5], 11, 1], ['index', 37.4, 39.5, [12, 8.5, 7], 7, 6]];

export class Glyph {
  constructor(svg, text) {
    this.text = text;
    const seg = (x, y, w, h, link) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="3" data-link="${link}"/>`;
    const digit = (x, base, w, heights, first, lean) => {
      let y = base, out = `<g transform="rotate(${lean} ${x} ${base})">`;
      heights.forEach((h, i) => { y -= h; out += seg(x - w / 2, y, w, h, first + i); y -= 1.3; });
      return out + '</g>';
    };
    let out = `<path d="M8 44.5h31.5c2 0 3.3 1.3 3.3 3.3v5.7c0 7.200-5.800 13-13 13h-11.800c-7.200 0-13-5.800-13-13v-6c0-1.700 1.300-3 3-3z" data-link="1"/>`;
    for (const [, x, base, heights, first, lean] of FINGERS) out += digit(x, base + 3, 7.8, heights, first + 1, lean);
    out += digit(46, 58, 8.2, [10.5, 9, 7.5], 4, 40);
    svg.innerHTML = out;
    this.parts = new Map([...svg.querySelectorAll('[data-link]')].map(r => [+r.dataset.link, r]));
    this.now = '';
  }

  show(play) {
    const closing = play.state === 'reach' && play.t > .5, on = play.state === 'hold' || closing || (play.mode === 'touch' && play.stroking > .5);
    // Joint links without a drawing of their own count towards their neighbour.
    const links = on ? [...new Set(play.contacts.map(c => ({ 2: 4, 3: 4, 7: 8, 11: 12, 15: 16, 19: 20 })[c.link] ?? c.link))].sort((a, b) => a - b) : [], mark = links.join();
    if (mark === this.now) return;
    this.now = mark;
    for (const [k, r] of this.parts) r.classList.toggle('on', links.includes(k));
    const parts = new Set(on ? play.contacts.map(c => c.finger) : []), palm = parts.delete('palm'), fingers = [...parts].map(f => NAMES[f]).filter(Boolean);
    const words = [fingers.length > 3 ? `${fingers.length} fingers` : fingers.join(', '), palm ? 'palm' : ''].filter(Boolean).join(' and ');
    this.text.textContent = words || 'none';
  }
}
