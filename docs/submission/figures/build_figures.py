"""Rebuild report illustrations from the recorded project evidence.

Run from any directory. Assets are written alongside this script. The repository
layout is detected when this file is distributed under docs/submission/figures.
"""
from pathlib import Path
from datetime import datetime, timezone, timedelta
import csv, json, hashlib
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle
from matplotlib.lines import Line2D
import numpy as np

HERE=Path(__file__).resolve().parent
REPO=next((p for p in HERE.parents if (p/'sql/001_schema.sql').exists()),HERE/'project')
OUT=HERE/'assets' if (HERE/'project').exists() else HERE
OUT.mkdir(exist_ok=True)
EVIDENCE=REPO/'docs/verification-2026-12-03'
ARCHIVE=EVIDENCE/'production-archive'
TEAL='#006770'; GOLD='#A38A55'; INK='#15343C'; MUTED='#50666B'
PALE='#EFF6F6'; EDGE='#BDD2D3'; RED='#9B4D46'; BLUE='#316DA8'
plt.rcParams.update({'font.family':'Arial','font.size':18,'text.color':INK,
    'axes.labelcolor':INK,'xtick.color':MUTED,'ytick.color':MUTED,
    'svg.fonttype':'none','pdf.fonttype':42,'savefig.facecolor':'white'})

manifest=json.loads((ARCHIVE/'manifests/forecast-34.json').read_text())
trace=json.loads((EVIDENCE/'production-trace-run34.json').read_text())
assert manifest['run_id']==34 and manifest['accepted_cells']==576 and not manifest['is_test']
series={}; verified=[]; csv_rows=[]
for c in manifest['cities']:
    raw=(ARCHIVE/c['raw_path']).read_bytes()
    digest=hashlib.sha256(raw).hexdigest(); assert digest==c['raw_sha256']
    data=json.loads(raw); h=data['hourly']; ts=h['time']
    assert len(ts)==48 and all(b-a==3600 for a,b in zip(ts,ts[1:]))
    assert all(len(h[k])==48 for k in ['temperature_2m','relative_humidity_2m','apparent_temperature'])
    assert all(isinstance(v,(int,float)) and 0<=v<=100 for v in h['relative_humidity_2m'])
    series[c['city_name']]=h
    verified.append({'city':c['city_name'],'path':c['raw_path'],'sha256':digest,'hours':48})
    for i,t in enumerate(ts):
        dt=datetime.fromtimestamp(t,timezone.utc)
        csv_rows.append({'city':c['city_name'],'city_id':c['city_id'],'valid_at_utc':dt.isoformat(),
            'valid_at_saudi':dt.astimezone(timezone(timedelta(hours=3))).isoformat(),
            **{k:h[k][i] for k in ['temperature_2m','relative_humidity_2m','apparent_temperature']}})
with (OUT/'run34-forecast-values.csv').open('w',encoding='utf-8',newline='') as f:
    writer=csv.DictWriter(f,fieldnames=list(csv_rows[0]));writer.writeheader();writer.writerows(csv_rows)

def canvas(width,height):
    fig=plt.figure(figsize=(width,height));ax=fig.add_axes([0,0,1,1]);ax.set(xlim=(0,width),ylim=(0,height));ax.axis('off');return fig,ax

def label(ax,x,y,text,size=20,color=INK,weight='normal',ha='left',va='top',**kw):
    return ax.text(x,y,text,fontsize=size,color=color,fontweight=weight,ha=ha,va=va,**kw)

def box(ax,x,y,w,h,title,body,accent=TEAL,fill=PALE,title_size=22,body_size=18):
    ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle='round,pad=0.015,rounding_size=0.09',facecolor=fill,edgecolor=EDGE,lw=1.4))
    ax.add_patch(Rectangle((x,y+h-.10),w,.10,facecolor=accent,edgecolor='none'))
    label(ax,x+.19,y+h-.27,title,title_size,accent,'bold')
    label(ax,x+.19,y+h-.70,body,body_size,linespacing=1.30)

def arrow(ax,points,color=TEAL,lw=2.1,style='-'):
    for a,b in zip(points[:-2],points[1:-1]):ax.plot([a[0],b[0]],[a[1],b[1]],color=color,lw=lw,linestyle=style,zorder=2)
    ax.add_patch(FancyArrowPatch(points[-2],points[-1],arrowstyle='-|>',mutation_scale=17,lw=lw,color=color,linestyle=style,zorder=3))

def save(fig,name):
    fig.canvas.draw()
    renderer=fig.canvas.get_renderer()
    outside=[]
    for t in fig.findobj(matplotlib.text.Text):
        if not t.get_visible() or not t.get_text():continue
        bb=t.get_window_extent(renderer)
        if bb.x0 < -1 or bb.y0 < -1 or bb.x1>fig.bbox.width+1 or bb.y1>fig.bbox.height+1:
            outside.append(t.get_text())
    assert not outside,(name,outside)
    for ext in ['svg','pdf','png']:
        fig.savefig(OUT/(name+'.'+ext),dpi=360,pad_inches=0)
    plt.close(fig)

def architecture():
    fig,ax=canvas(13,6.65)
    label(ax,.12,6.52,'FROM SOURCE TO A VERIFIED LOCAL VIEW',24,TEAL,'bold')
    label(ax,.12,6.05,'External generation: Open-Meteo forecast models and geocoding reference',18,MUTED)
    ax.add_patch(FancyBboxPatch((.08,.49),12.84,4.85,boxstyle='round,pad=0.01,rounding_size=0.12',facecolor='white',edgecolor=EDGE,lw=1.2))
    label(ax,.28,5.14,'LOCAL LAPTOP',16,GOLD,'bold')
    label(ax,4.12,5.14,'Collector, PostgreSQL and dashboard containers',16,MUTED)
    xs=[.28,3.51,6.74,9.97];w=2.75;y=2.98;h=1.70
    items=[('01  INGESTION','Python collector\nHourly GET requests\nBounded retries'),
           ('02  STORAGE','Original JSON bytes\nRequest + metadata\nSHA-256 + manifest'),
           ('03  TRANSFORM','Flatten and enrich\nPydantic + Pandera\nCell and batch checks'),
           ('04  SERVING','Streamlit + Plotly\nRead-only SQL views\nConsistent snapshot')]
    for x,(title,body) in zip(xs,items):box(ax,x,y,w,h,title,body,title_size=18,body_size=16)
    arrow(ax,[(2.40,5.55),(2.40,4.72)])
    for a,b in [(0,1),(1,2)]:arrow(ax,[(xs[a]+w+.03,3.81),(xs[b]-.04,3.81)])
    box(ax,.52,.88,5.16,1.28,'QUARANTINE','Invalid cell + source record + reason',RED,'#FCF4F2',19,16)
    box(ax,6.74,.88,5.98,1.28,'POSTGRESQL STORAGE','Accepted values + run marker in one transaction',TEAL,PALE,19,16)
    arrow(ax,[(7.25,2.94),(7.25,2.57),(3.13,2.57),(3.13,2.20)],RED)
    label(ax,3.34,2.52,'Rejected cells',16,RED)
    arrow(ax,[(8.55,2.94),(8.55,2.20)])
    label(ax,8.76,2.57,'Accepted',16,TEAL)
    arrow(ax,[(11.38,2.20),(11.38,2.94)])
    label(ax,.12,.29,'Structural or database failure preserves the last valid publication.',18,MUTED)
    save(fig,'architecture')

def er_model():
    fig,ax=canvas(13,10)
    label(ax,.15,9.87,'FOUR CORE TABLES, SIX FOREIGN KEYS',25,TEAL,'bold')
    label(ax,.15,9.38,'Key fields and provenance links from the implemented PostgreSQL schema',18,MUTED)
    def table(x,y,w,h,title,lines):
        ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle='round,pad=0.015,rounding_size=0.08',facecolor='white',edgecolor=EDGE,lw=1.5))
        ax.add_patch(Rectangle((x,y+h-.63),w,.63,facecolor=TEAL,edgecolor='none'))
        label(ax,x+.21,y+h-.15,title,24,'white','bold')
        for i,(line,kind) in enumerate(lines):
            label(ax,x+.21,y+h-.88-i*.43,line,18,TEAL if kind=='key' else INK,'bold' if kind=='key' else 'normal')
    table(.15,4.87,5.25,3.88,'cities',[
        ('PK  city_id','key'),('name, latitude, longitude',''),('timezone, country_code',''),
        ('feature_code, admin_region',''),('source_record',''),('FK  geo_run_id','key'),('geo_* source evidence','')])
    table(7.28,6.48,5.57,2.27,'weather_variables',[
        ('PK  variable_id','key'),('UQ  source_key','key'),('unit','')])
    table(.15,.73,5.25,3.02,'ingestion_runs',[
        ('PK  run_id','key'),('kind, is_test, status',''),('reference_hour, publication time',''),
        ('config, manifest and counters',''),('code_revision, error details','')])
    table(7.28,.73,5.57,5.00,'weather_values',[
        ('PK  (city_id, variable_id, valid_at)','key'),('FK  city_id','key'),('FK  variable_id','key'),
        ('FK  first_seen_run_id','key'),('FK  last_seen_run_id','key'),('FK  last_changed_run_id','key'),
        ('value, unit, retrieved_at',''),('raw_path, raw_sha256',''),('json_pointer, *_at audit times','')])
    # Arrows point from the foreign-key table to the referenced table.
    arrow(ax,[(2.65,4.81),(2.65,3.80)])
    label(ax,.35,4.52,'1  geo_run_id',17,TEAL,weight='bold')
    arrow(ax,[(7.23,4.28),(6.13,4.28),(6.13,7.85),(5.45,7.85)])
    label(ax,5.57,8.36,'2  city_id',17,TEAL,weight='bold')
    arrow(ax,[(10.10,5.78),(10.10,6.43)])
    label(ax,10.32,6.21,'3  variable_id',17,TEAL,weight='bold')
    for i,(y,name) in enumerate([(3.12,'first_seen'),(2.48,'last_seen'),(1.84,'last_changed')],4):
        arrow(ax,[(7.23,y),(5.45,y)])
        label(ax,6.32,y+.13,str(i),16,'white','bold',ha='center',va='center',bbox=dict(boxstyle='circle,pad=.20',fc=TEAL,ec='white',lw=1.2))
    label(ax,.15,.30,'Arrow: FK table to referenced PK. Links 4-6 are the three run references on weather_values.',17,MUTED)
    save(fig,'er-model')

def forecast_chart():
    colors={'Makkah':TEAL,'Jeddah':'#94702D','Riyadh':BLUE,'Dammam':'#A34E47'}
    patterns={'Makkah':'-','Jeddah':(0,(7,2)),'Riyadh':(0,(3,2)),'Dammam':(0,(7,2,2,2))}
    fig,axes=plt.subplots(2,1,figsize=(12.8,9.2),sharex=True)
    fig.subplots_adjust(left=.095,right=.95,top=.75,bottom=.12,hspace=.40)
    fig.text(.035,.97,'48-HOUR FORECAST PROFILE',fontsize=26,color=TEAL,weight='bold',va='top')
    fig.text(.035,.905,'Production Run 34   /   3-4 December 2026   /   Asia/Riyadh (UTC+3)',fontsize=18,color=MUTED)
    handles=[Line2D([0],[0],color=colors[c],ls=patterns[c],lw=3,label=c) for c in colors]
    fig.legend(handles=handles,loc='upper left',bbox_to_anchor=(.077,.87),ncol=4,frameon=False,fontsize=18,handlelength=2.5,columnspacing=1.9)
    for ax,key,title,unit,ylim in zip(axes,['temperature_2m','relative_humidity_2m'],['Forecast temperature','Relative humidity'],['°C','%'],[(12,34),(0,100)]):
        ax.set_facecolor('white');ax.axvspan(1,24,color=GOLD,alpha=.12,lw=0,zorder=0)
        for city,h in series.items():
            ax.plot(np.arange(48),h[key],color=colors[city],ls=patterns[city],lw=2.8,label=city)
        ax.set_title(title,loc='left',fontsize=22,weight='bold',pad=13,color=INK)
        ax.set_ylabel(unit,fontsize=19,rotation=0,labelpad=22);ax.set_ylim(*ylim);ax.set_xlim(0,47)
        ax.grid(axis='y',color='#D9E2E3',lw=.8);ax.set_axisbelow(True)
        for s in ['top','right']:ax.spines[s].set_visible(False)
        for s in ['left','bottom']:ax.spines[s].set_color(EDGE)
        ax.tick_params(labelsize=17,length=0,pad=9)
    axes[0].text(.018,.94,'Shaded: next-24-hour heat-analysis window',transform=axes[0].transAxes,fontsize=16,color=MUTED,va='top')
    ticks=[0,6,12,18,24,30,36,42,47]
    axes[1].set_xticks(ticks,[f'{(t%24):02d}:00\n{3+t//24:02d} Dec' for t in ticks],fontsize=16)
    axes[1].get_xticklabels()[-1].set_horizontalalignment('right')
    fig.text(.035,.028,'Source: four archived Open-Meteo responses; all 576 values accepted. Model forecasts, captured at execution time.',fontsize=15,color=MUTED)
    save(fig,'forecast-profile')

def lineage():
    cell=trace['cell'];assert cell['value']==21.5 and cell['last_seen_run_id']==34
    assert cell['first_seen_run_id']==cell['last_changed_run_id']==2
    assert cell['raw_sha256']==verified[0]['sha256'] and cell['json_pointer']=='/hourly/temperature_2m/0'
    fig,ax=canvas(13,7.2)
    label(ax,.15,7.03,'ONE VALUE, A COMPLETE SOURCE CHAIN',25,TEAL,'bold')
    label(ax,.15,6.54,'Makkah temperature at 00:00 Saudi time on 3 December 2026',19,MUTED)
    box(ax,.15,3.46,3.86,2.46,'01  ARCHIVED RESPONSE','Open-Meteo forecast\nRun 34 / response.bin\nSHA-256: 9bebb6dc8205...',title_size=18,body_size=18)
    box(ax,4.57,3.46,3.86,2.46,'02  SOURCE FIELD','/hourly/temperature_2m/0\nRaw value: 21.5 °C\nTime: 2026-12-02 21:00 UTC',title_size=20,body_size=17)
    box(ax,8.99,3.46,3.86,2.46,'03  VALIDATED CELL','Pydantic + Pandera\nCity 104515 / variable 1\nUnit and hourly UTC key',title_size=20,body_size=18)
    arrow(ax,[(4.06,4.68),(4.52,4.68)]);arrow(ax,[(8.48,4.68),(8.94,4.68)])
    box(ax,7.13,.68,5.72,2.13,'04  POSTGRESQL ROW','weather_values: 21.5 °C\nfirst_seen = 2; last_seen = 34\nlast_changed = 2',title_size=20,body_size=18)
    box(ax,.15,.68,5.72,2.13,'05  DASHBOARD','v_weather_enriched / selected Run 34\n21.5 °C displayed with the same source key',title_size=20,body_size=18)
    arrow(ax,[(10.94,3.41),(10.94,2.86)])
    arrow(ax,[(7.08,1.74),(5.92,1.74)])
    label(ax,.15,.30,'SHA-256 verifies source-byte identity; it does not establish forecast accuracy.',18,MUTED)
    save(fig,'value-lineage')

architecture();er_model();forecast_chart();lineage()
summary={'run_id':34,'reference_hour':manifest['reference_hour'],'source_responses_verified':verified,
    'rows':len(csv_rows),'cells':len(csv_rows)*3,'time_points_per_city':48,'display_timezone':'Asia/Riyadh',
    'heat_window':'reference_hour < valid_at <= reference_hour + 24 hours',
    'maximum_temperature_next24':{city:max(h['temperature_2m'][1:25]) for city,h in series.items()},
    'hot_hours_next24':{city:sum(v>40 for v in h['temperature_2m'][1:25]) for city,h in series.items()},
    'trace_value':21.5,'trace_first_seen_run':2,'trace_last_seen_run':34,'trace_last_changed_run':2,
    'palette':{'university_teal':TEAL,'university_gold':GOLD,'text':INK},
    'files':[{'path':p.name,'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(OUT.iterdir()) if p.suffix in {'.png','.pdf','.svg','.csv'}]}
(OUT/'figure-data-verification.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
print(json.dumps({k:summary[k] for k in ['rows','cells','maximum_temperature_next24','hot_hours_next24']},indent=2))
