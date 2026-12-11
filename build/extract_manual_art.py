"""Extract the PDF's actual device vectors. No tracing, simplification or redrawing.

Run with pdfplumber (available in the bundled document Python runtime).
The only presentation transforms are translation, a 90-degree rotation,
uniform scaling in the UI, and a light stroke for the dark background.
"""
from pathlib import Path
import hashlib
import json
import pdfplumber

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'firmware/analysis/echo-nano-manual.pdf'
WEB=ROOT/'src/web'
REGIONS={'buttons':(32,73,49,172),'screen':(83,73,112,172)}


def main():
    manifest={'source':str(SOURCE.relative_to(ROOT)),'sha256':hashlib.sha256(SOURCE.read_bytes()).hexdigest(),'page':2,'views':{}}
    with pdfplumber.open(SOURCE) as pdf:
        page=pdf.pages[1]
        for name,(left,top,right,bottom) in REGIONS.items():
            # Keep whole source paths. The numbered annotation leaders extend
            # outside these device bounds and are not part of the hardware.
            objects=[o for items in page.objects.values() for o in items
                     if 'path' in o and o['x0']>=left and o['x1']<=right and o['top']>=top and o['bottom']<=bottom]
            x0=min(o['x0'] for o in objects);x1=max(o['x1'] for o in objects)
            y0=min(o['top'] for o in objects);y1=max(o['bottom'] for o in objects)
            width=y1-y0;height=x1-x0
            paths=[]
            for obj in objects:
                commands=[]
                for command,*points in obj['path']:
                    commands.append('Z' if command=='h' else command.upper()+' '+' '.join(str(n) for point in points for n in point))
                stroke='#d2d2d8' if obj['stroke'] else 'none'
                fill='#d2d2d8' if obj['fill'] else 'none'
                paths.append(f'<path d="{" ".join(commands)}" stroke="{stroke}" fill="{fill}" stroke-width="{obj["linewidth"]}"/>')
            svg=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-0.3 -0.3 {width+0.6} {height+0.6}" aria-label="Original ECHO NANO {name} view from the manual"><g transform="matrix(0 -1 1 0 {-y0} {x1})">'+''.join(paths)+'</g></svg>'
            (WEB/f'device-{name}.svg').write_text(svg,encoding='utf-8')
            manifest['views'][name]={'sourceBounds':[x0,y0,x1,y1],'sourcePathCount':len(objects),'width':width,'height':height,
                                     'pathsSha256':hashlib.sha256(json.dumps([o['path'] for o in objects],sort_keys=True).encode()).hexdigest()}
    (WEB/'device-source.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(json.dumps(manifest['views'],indent=2))


if __name__=='__main__':main()
