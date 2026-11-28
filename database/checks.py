#!/usr/bin/env python3
"""Sanity checks + example tool queries. Usage: python checks.py  (needs data loaded with --mock)"""
import os, psycopg2
con=psycopg2.connect(host=os.getenv('PGHOST','localhost'),port=os.getenv('PGPORT','5432'),user=os.getenv('PGUSER','postgres'),password=os.getenv('PGPASSWORD',''),dbname=os.getenv('PGDATABASE','utica'))
cur=con.cursor(); bad=0
def q(sql,*a): cur.execute(sql,a or None); return cur.fetchall()
def check(name,got,exp):
    global bad; ok=got==exp; bad+=not ok; print(('PASS ' if ok else 'FAIL ')+name+('' if ok else f'  got={got} expected={exp}'))
# 1. progress numbers (mock students)
P={r[0]:r[1:] for r in q("SELECT banner_id,credits_earned,credits_in_progress,credits_remaining,class_standing FROM student_progress")}
exp={'MOCK0001':(0,0,120,'Freshman'),'MOCK0002':(0,12,120,'Freshman'),'MOCK0003':(32,12,88,'Sophomore'),'MOCK0004':(64,16,56,'Junior'),'MOCK0005':(95,13,25,'Senior'),'MOCK0006':(62,13,58,'Junior'),'MOCK0007':(21,14,99,'Freshman'),'MOCK0008':(56,14,64,'Sophomore'),'MOCK0009':(0,6,30,None),'MOCK0010':(24,6,6,None)}
for k,v in exp.items(): check(f'progress {k}',tuple(P[k][i] if i<3 else P[k][3] for i in range(4)) if False else (int(P[k][0]),int(P[k][1]),int(P[k][2]),P[k][3]),v)
# 2. eligibility: is any prerequisite option fully met?
def eligible(b,c):
    r=q("SELECT bool_or(option_met), count(*) FROM student_option_status WHERE banner_id=%s AND course_code=%s",b,c)[0]
    return None if r[1]==0 else bool(r[0])   # None = no prerequisite
for b,c,e in [('MOCK0003','CSC 322',False),('MOCK0003','CSC 303',True),('MOCK0003','CSC 343',True),('MOCK0003','CSC 425',False),
              ('MOCK0004','CSC 433',True),('MOCK0004','CSC 417',False),('MOCK0001','CSC 101',None),('MOCK0001','CSC 102',False),
              ('MOCK0002','CSC 102',False),('MOCK0007','CSC 102',True),('MOCK0008','CSC 322',True),('MOCK0005','CSC 445',True)]:
    check(f'eligible {b} {c}',eligible(b,c),e)
# 3. data checks
check('CSC 322 sections',q("SELECT count(*) FROM sections WHERE course_code='CSC 322'")[0][0],0)
check('CSC 303 sections',q("SELECT count(*) FROM sections WHERE course_code='CSC 303'")[0][0],0)
check('CSC 201 Fall has 2 meeting blocks',q("SELECT count(*) FROM section_meetings m JOIN sections s USING(crn) WHERE s.course_code='CSC 201' AND s.term='Fall 2026' AND m.crn='8920'")[0][0],2)
check('18 cross-list links',q("SELECT count(*) FROM courses WHERE meets_with IS NOT NULL")[0][0],18)
check('every cross-list is symmetric',q("SELECT count(*) FROM courses a JOIN courses b ON a.meets_with=b.course_code WHERE b.meets_with IS DISTINCT FROM a.course_code")[0][0],0)
check('BS major courses = 12',q("SELECT count(*) FROM program_requirements WHERE program='Computer Science (B.S.)' AND requirement_group='Major Course Requirements'")[0][0],12)
# 4. policy full-text search
r=q("SELECT section,left(text,70),ts_rank(tsv,query) FROM policy_passages, websearch_to_tsquery('english','transfer credits') query WHERE tsv @@ query ORDER BY 3 DESC LIMIT 3")
check('policy search finds transfer passages',len(r)>0 and 'ransfer' in (r[0][0]+r[0][1]),True); print('   top hit:',r[0][:2] if r else None)
# 5. calendar: Spring 2027 H2 withdraw-type events
print('   sample calendar:',q("SELECT event,start_date FROM academic_calendar WHERE term='Spring 2027' AND calendar='ground' AND part_of_term='1' AND event ILIKE '%withdraw%' ORDER BY start_date LIMIT 2"))
# 6. Gen Ed attribute search
check('Gen Ed sections with Culture and Society attr > 0',q("SELECT count(*)>0 FROM section_gen_ed_attributes WHERE attribute='Culture and Society'")[0][0],True)

# 7. agent tools (tools.py)
from tools import login, general_tools
def st(b,c): return login(b,con).check_eligibility(c)['prerequisite_status']
for b,c,e in [('MOCK0003','CSC 322','met_if_taken_concurrently'),('MOCK0003','CSC 303','met'),('MOCK0003','CSC 425','not_met'),('MOCK0004','CSC 417','not_met'),
              ('MOCK0002','CSC 102','not_met'),('MOCK0001','CSC 101','no_prerequisites'),('MOCK0002','MAT 201','cannot_verify'),('MOCK0007','CSC 102','met'),
              ('MOCK0008','CSC 322','met'),('MOCK0005','CSC 445','met'),('MOCK0007','CYB 355','not_met')]:
    check(f'tool eligibility {b} {c}',st(b,c),e)
check('Sophia already passed CSC 201',login('MOCK0008',con).check_eligibility('CSC 201')['already_passed'],True)
check('unknown Banner ID',login('NOPE',con),None)
try: general_tools(con).get_my_profile(); check('student tool needs login',False,True)
except PermissionError: check('student tool needs login',True,True)
check('get_course normalises code',general_tools(con).get_course('csc322')['course_code'],'CSC 322')
check('CSC 322 no-section note',bool(general_tools(con).get_course('CSC 322').get('section_note')),True)
def groups(b): return {(g['group'],g['sub_group']):g for p in login(b,con).get_my_requirements()['programs'] if not p['program'].startswith('General') for g in p['groups']}
z=groups('MOCK0010'); check('Zara groups',sorted(k[0] for k in z),['Core','Electives','Specializations','Thesis or Project'])
check('Zara specialization is her track only',{k[1] for k in z if k[0]=='Specializations'},{'Software Development'})
check('Zara project in progress',[c['status'] for c in z[('Thesis or Project',None)]['courses'] if c['course_code']=='CSC 699' or c['course_code']=='CSC 698'],['in_progress','not_taken'])
e=groups('MOCK0005'); check('Emma only her concentration',sorted(k[0] for k in e if k[0].startswith('Concentration')),['Concentration: Software Development'])
check('Emma concentration statuses',sorted({c['status'] for c in e[('Concentration: Software Development',None)]['courses']}),['completed','in_progress'])
n=login('MOCK0002',con).get_my_requirements(); check('Noah no concentration note',any('concentration' in x for x in n['notes']),True)
check('Noah no concentration groups',[k for k in groups('MOCK0002') if k[0].startswith('Concentration')],[])
check('find_sections empty for CSC 303',general_tools(con).find_sections('CSC 303')['count'],0)
check('find_sections Tuesday finds rows',general_tools(con).find_sections(day='Tuesday')['count']>0,True)
print('\n'+('ALL CHECKS PASSED' if not bad else f'{bad} CHECK(S) FAILED'))
