"""Original angular pixel lettering for SNOWYDAY, kept as editable vector geometry."""
from pathlib import Path
import json

GLYPHS={
 'S':['01111','11000','11000','01110','00011','00011','11110'],
 'N':['10001','11001','11001','10101','10011','10011','10001'],
 'O':['01110','10001','10001','10001','10001','10001','01110'],
 'W':['10001','10001','10001','10101','10101','11111','01010'],
 'Y':['10001','11011','01010','00100','00100','00100','00100'],
 'D':['11100','11010','11011','11011','11011','11010','11100'],
 'A':['00100','01010','11011','11011','11111','11011','11011'],
}

def path_for(word):
    x=0;paths=[]
    for letter in word:
        rows=GLYPHS[letter]
        for y,row in enumerate(rows):
            start=None
            for col,value in enumerate(row+'0'):
                if value=='1' and start is None:start=col
                if value=='0' and start is not None:
                    paths.append(f'M{x+start} {y}h{col-start}v1h-{col-start}z');start=None
        x+=len(rows[0])+2
    return ' '.join(paths),x-2

def main():
    web=Path(__file__).resolve().parents[1]/'web'
    path,width=path_for('SNOWYDAY')
    (web/'snowyday-logo.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} 7" role="img" aria-label="SNOWYDAY" shape-rendering="crispEdges"><path fill="#f3f3f3" d="{path}"/></svg>')
    path,width=path_for('S')
    (web/'mark.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-3 -3 {width+6} 13" shape-rendering="crispEdges"><path fill="#f3f3f3" d="{path}"/></svg>')
    (web/'brand-glyphs.json').write_text(json.dumps(GLYPHS))

if __name__=='__main__':main()
