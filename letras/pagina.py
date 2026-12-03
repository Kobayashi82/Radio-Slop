"""Página para juzgar de oído: cada canción con la letra vieja y la nueva iluminándose a la vez.

    uv run python pagina.py <prueba.json | experimento.json> <charts> <salida.html> [variante]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HTML = """<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><title>Letras: vieja contra nueva</title>
<style>
body{font-family:system-ui,sans-serif;background:#14161a;color:#ddd;margin:0;padding:16px}
h1{font-size:18px;margin:0 0 12px}
#lista{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
#lista button{background:#252830;color:#ccc;border:1px solid #333;border-radius:6px;padding:5px 9px;cursor:pointer;font-size:13px}
#lista button.on{background:#3a5bd9;color:#fff}
#lista button .m{opacity:.6;font-size:11px}
audio{width:100%;margin-bottom:10px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.col h2{font-size:14px;margin:0 0 6px;color:#9ab}
.box{height:62vh;overflow-y:auto;background:#1b1e24;border-radius:8px;padding:10px;scroll-behavior:smooth}
.l{padding:3px 6px;border-radius:4px;margin:1px 0;cursor:pointer;color:#777}
.l.act{background:#262b36;color:#eee}
.l .t{font-size:11px;color:#556;margin-right:6px;font-variant-numeric:tabular-nums}
.w.on{color:#ffd54a}
.l.dud{border-left:3px solid #c55}
.l.wh{border-left:3px solid #4a8fe0;font-style:italic}
.nota{font-size:12px;color:#889;margin:6px 0 10px}
</style></head><body>
<h1>Letras: Music Hero (izquierda) contra la nueva (derecha)</h1>
<div class="nota">Pulsa una línea para saltar ahí. A la derecha, en rojo: líneas del texto que Whisper no oyó (colocadas solo por el alineado); en azul y cursiva: lo que Whisper oyó y no estaba en el texto.</div>
<div id="lista"></div>
<audio id="au" controls></audio>
<div class="cols"><div class="col"><h2>Vieja</h2><div class="box" id="b0"></div></div>
<div class="col"><h2>Nueva</h2><div class="box" id="b1"></div></div></div>
<script>
const D = __DATA__;
const au = document.getElementById('au');
let cur = null;
function fmt(ms){const s=ms/1000;return Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0');}
function pinta(box, lines){
  box.innerHTML='';
  lines.forEach(l=>{
    const d=document.createElement('div'); d.className='l'+(l.origen==='whisper'?' wh':(l.zona===false?' dud':''));
    d.innerHTML='<span class="t">'+fmt(l.start_ms)+'</span>';
    l.words.forEach(w=>{const s=document.createElement('span');s.className='w';s.textContent=w.text;
      s.dataset.a=w.start_ms;s.dataset.b=w.end_ms;d.appendChild(s);});
    d.dataset.a=l.start_ms; d.dataset.b=l.end_ms;
    d.onclick=()=>{au.currentTime=l.start_ms/1000-0.3;au.play();};
    box.appendChild(d);
  });
}
function abre(i){
  cur=D[i];
  document.querySelectorAll('#lista button').forEach((b,j)=>b.classList.toggle('on',j===i));
  au.src=cur.src; pinta(document.getElementById('b0'),cur.vieja); pinta(document.getElementById('b1'),cur.nueva);
}
D.forEach((s,i)=>{const b=document.createElement('button');
  b.innerHTML=s.nombre+' <span class="m">'+s.marca+'</span>';b.onclick=()=>abre(i);document.getElementById('lista').appendChild(b);});
function tick(){
  const t=au.currentTime*1000;
  ['b0','b1'].forEach(id=>{const box=document.getElementById(id);let act=null;
    box.querySelectorAll('.l').forEach(l=>{const on=t>=+l.dataset.a-150&&t<=+l.dataset.b+400;l.classList.toggle('act',on);if(on&&!act)act=l;
      l.querySelectorAll('.w').forEach(w=>w.classList.toggle('on',t>=+w.dataset.a&&t<=+w.dataset.b+120));});
    if(act&&act!==box._act){box._act=act;box.scrollTop=act.offsetTop-box.offsetTop-box.clientHeight/3;}});
  requestAnimationFrame(tick);
}
abre(0); tick();
</script></body></html>
"""


def main() -> int:
    prueba, charts, salida = (Path(x) for x in sys.argv[1:4])
    variante = sys.argv[4] if len(sys.argv) > 4 else None
    datos = []
    for r in json.loads(prueba.read_text(encoding="utf-8")):
        vieja = json.loads((charts / r["chart"] / "lyrics.json").read_text(encoding="utf-8"))["lines"]
        nueva = r["por_coste"][variante] if variante else {"medida": r["nueva"], "lines": r["lines"]}
        marca = f"{r['vieja'].get('rel_bad', '-')}→{nueva['medida'].get('rel_bad', '-')}"
        datos.append({"nombre": f"{r['artist']} – {r['title']}", "marca": marca,
                      "src": Path(r["audio"]).as_uri(), "vieja": vieja, "nueva": nueva["lines"]})
    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text(HTML.replace("__DATA__", json.dumps(datos, ensure_ascii=False)), encoding="utf-8")
    print(salida)
    return 0


if __name__ == "__main__":
    sys.exit(main())
