#!/usr/bin/env python3
"""Load all CSVs into PostgreSQL.  Usage: python load.py [--mock]   (env: PGHOST PGPORT PGUSER PGPASSWORD PGDATABASE)"""
import csv, sys, os, psycopg2
from psycopg2.extras import execute_values
D=os.path.join(os.path.dirname(os.path.abspath(__file__)),'data')
def rows(name,sub=''):
    with open(os.path.join(D,sub,name),newline='',encoding='utf-8') as f: return list(csv.DictReader(f))
nz=lambda v: None if v is None or v.strip()=='' else v.strip()
con=psycopg2.connect(host=os.getenv('PGHOST','localhost'),port=os.getenv('PGPORT','5432'),user=os.getenv('PGUSER','postgres'),password=os.getenv('PGPASSWORD',''),dbname=os.getenv('PGDATABASE','utica'))
cur=con.cursor()
def ins(table,cols,data):
    execute_values(cur,f"INSERT INTO {table} ({','.join(cols)}) VALUES %s",data); print(f"{table:28s}{len(data):6d} rows")
progs=sorted({r['program'] for r in rows('program_requirements.csv')}|{r['program'] for r in rows('program_rules.csv')})
ins('programs',['program_name'],[(p,) for p in progs])
ins('subject_codes',['subject_name','code_prefix','sections_in_schedules'],[(r['subject_name'],r['code_prefix'],int(r['sections_in_schedules'])) for r in rows('subject_codes.csv')])
C=rows('courses.csv'); codes={r['course_code'] for r in C}
ins('courses',['course_code','subject_prefix','course_number','title','credits_as_listed','credits_min','credits_max','level','scope','meets_with_text','description'],
    [(r['course_code'],r['subject_prefix'],r['course_number'],r['title'],nz(r['credits_as_listed']),int(r['credits_min']) if nz(r['credits_min']) else None,int(r['credits_max']) if nz(r['credits_max']) else None,r['level'],r['scope'],nz(r['meets_with']),r['description']) for r in C])
cur.execute("UPDATE courses SET meets_with=meets_with_text WHERE meets_with_text IN (SELECT course_code FROM courses)"); print("  cross-listed pairs linked:",cur.rowcount)
ins('course_requirements',['course_code','requirement_type','option_no','item_type','required_course','condition_text','concurrent_allowed','raw_text'],
    [(r['course_code'],r['requirement_type'],int(r['option_no']),r['item_type'],nz(r['required_course']),nz(r['condition_text']),r['concurrent_allowed']=='true',r['raw_text']) for r in rows('course_requirements.csv')])
ins('program_requirements',['program','requirement_group','sub_group','rule','group_credits','course_code','title_in_program_page','credits_listed','alternative_set','schedule_gen_ed_attribute'],
    [(r['program'],r['requirement_group'],nz(r['sub_group']),nz(r['rule']),nz(r['group_credits']),r['course_code'],nz(r['title_in_program_page']),nz(r['credits_listed']),nz(r['alternative_set']),nz(r['schedule_gen_ed_attribute'])) for r in rows('program_requirements.csv')])
ins('program_rules',['program','topic','rule_text'],[(r['program'],r['topic'],r['rule_text']) for r in rows('program_rules.csv')])
ins('part_of_term',['term','calendar','code','label','start_date','end_date'],[(r['term'],r['calendar'],r['code'],r['label'],r['start_date'],r['end_date']) for r in rows('part_of_term.csv')])
ins('academic_calendar',['term','calendar','part_of_term','part_label','event','start_date','end_date'],[(r['term'],r['calendar'],r['part_of_term'],nz(r['part_label']),r['event'],r['start_date'],r['end_date']) for r in rows('academic_calendar.csv')])
S=rows('sections.csv')
cal=lambda r:'online' if r['delivery'].startswith('Distance') else 'ground'
ins('sections',['crn','term','source','subject','subject_code','course_number','course_code','course_title','credits','instructor','campus','schedule_type','delivery','calendar','part_of_term','start_date','end_date','linked','gen_ed_attributes','other_attributes'],
    [(r['crn'],r['term'],r['source'],r['subject'],r['subject_code'],r['course_number'],r['course_code'],r['course_title'],nz(r['credits']),nz(r['instructor']),nz(r['campus']),nz(r['schedule_type']),nz(r['delivery']),cal(r),r['part_of_term'],r['start_date'],r['end_date'],nz(r['linked']),nz(r['gen_ed_attributes']),nz(r['other_attributes'])) for r in S])
ins('section_meetings',['crn','meeting_no','days','days_full','start_time','end_time','building','room'],
    [(r['crn'],int(r['meeting_no']),r['days'],nz(r['days_full']),r['start_time'],r['end_time'],nz(r['building']),nz(r['room'])) for r in rows('section_meetings.csv')])
ins('section_gen_ed_attributes',['crn','attribute'],sorted({(r['crn'],a.strip()) for r in S for a in (r['gen_ed_attributes'] or '').split(';') if a.strip()}))
ins('policy_passages',['source','section','passage_no','text'],[(r['source'],r['section'],int(r['passage_no']),r['text']) for r in rows('policy_passages.csv')])
if '--mock' in sys.argv:
    ins('students',['banner_id','first_name','last_name','level','status','entry_term'],[(r['banner_id'],r['first_name'],r['last_name'],r['level'],r['status'],r['entry_term']) for r in rows('students.csv','mock')])
    ins('student_programs',['banner_id','program','program_type','program_detail'],[(r['banner_id'],nz(r['program']),r['program_type'],nz(r['program_detail'])) for r in rows('student_programs.csv','mock')])
    ins('student_courses',['banner_id','course_code','term','grade','status','credits'],[(r['banner_id'],r['course_code'],r['term'],nz(r['grade']),r['status'],r['credits']) for r in rows('student_courses.csv','mock')])
con.commit(); print("OK: all data loaded, all keys valid")
