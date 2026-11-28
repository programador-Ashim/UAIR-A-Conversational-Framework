"""
Agent tools for the Utica CS course chatbot.  Every function returns plain dicts/lists (JSON-safe).
The LLM only chooses which tool to call and words the answer; every fact comes from the database.

    from tools import login
    t = login("MOCK0003")          # returns AdvisorTools bound to this student, or None if the ID is unknown
    t.get_course("CSC 322")        # general tools: same for everyone
    t.check_eligibility("CSC 322") # student tools: always use the logged-in student, never an ID typed in chat

Connection: env PGHOST PGPORT PGUSER PGPASSWORD PGDATABASE (same as load.py).
The agent gives facts only, no recommendations.
"""
import os, re, datetime, decimal, psycopg2, psycopg2.extras

def connect():
    return psycopg2.connect(host=os.getenv('PGHOST','localhost'),port=os.getenv('PGPORT','5432'),user=os.getenv('PGUSER','postgres'),
                            password=os.getenv('PGPASSWORD',''),dbname=os.getenv('PGDATABASE','utica'))

def norm_code(text):
    """'csc101', 'CSC  101', 'csc 101' -> 'CSC 101'"""
    m=re.match(r'\s*([A-Za-z]{2,4})\s*[-]?\s*(\d{3}[A-Za-z]?)\s*$',str(text))
    return f"{m.group(1).upper()} {m.group(2).upper()}" if m else str(text).strip().upper()

def _clean(x):
    if isinstance(x,dict): return {k:_clean(v) for k,v in x.items()}
    if isinstance(x,(list,tuple)): return [_clean(v) for v in x]
    if isinstance(x,decimal.Decimal): return int(x) if x==x.to_integral() else float(x)
    if isinstance(x,(datetime.date,datetime.datetime,datetime.time)): return x.isoformat(timespec='minutes') if isinstance(x,datetime.time) else x.isoformat()
    return x

DAY_NAMES={'M':'Monday','T':'Tuesday','W':'Wednesday','R':'Thursday','F':'Friday','S':'Saturday','U':'Sunday'}
DAY_WORDS={'monday':'M','tuesday':'T','wednesday':'W','thursday':'R','friday':'F','saturday':'S','sunday':'U','mon':'M','tue':'T','tues':'T','wed':'W','thu':'R','thur':'R','thurs':'R','fri':'F','sat':'S','sun':'U'}

class AdvisorTools:
    def __init__(self, conn, banner_id=None):
        self.conn=conn; self.banner_id=banner_id
    def _q(self,sql,args=None):
        with self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as c:
            c.execute(sql,args); return [dict(r) for r in c.fetchall()]
    def _need_student(self):
        if not self.banner_id: raise PermissionError("No student is logged in")

    # ------------------------------------------------------------------ general tools
    def get_prerequisites(self, course_code):
        """Prerequisites and corequisites of one course. Items in one option are ALL required; meeting ANY ONE option is enough."""
        code=norm_code(course_code)
        rows=self._q("""SELECT r.requirement_type,r.option_no,r.item_type,r.required_course,c.title,r.condition_text,r.concurrent_allowed
                        FROM course_requirements r LEFT JOIN courses c ON c.course_code=r.required_course
                        WHERE r.course_code=%s ORDER BY r.requirement_type,r.option_no,r.req_id""",(code,))
        out={'course_code':code,'prerequisites':[],'corequisites':[],'pre_or_corequisites':[]}
        key={'prerequisite':'prerequisites','corequisite':'corequisites','pre_or_corequisite':'pre_or_corequisites'}
        opts={}
        for r in rows:
            item=({'course':r['required_course'],'title':r['title'],**({'may_be_taken_concurrently':True} if r['concurrent_allowed'] else {})} if r['item_type']=='course' else {'condition':r['condition_text']})
            opts.setdefault((r['requirement_type'],r['option_no']),[]).append(item)
        for (t,n),items in opts.items(): out[key[t]].append({'option':n,'all_of':items})
        out['how_to_read']="Complete ALL items inside any ONE option. Items marked 'condition' (placement test, permission, standing) cannot be checked from the transcript."
        out['has_prerequisites']=bool(out['prerequisites'])
        return _clean(out)

    def get_course(self, course_code):
        """Everything about one course: title, credits, level, description, cross-listed partner, prerequisites, and which terms have a section."""
        code=norm_code(course_code)
        r=self._q("SELECT * FROM courses WHERE course_code=%s",(code,))
        if not r: return {'found':False,'course_code':code,'message':f"{code} is not in the database (only Computer Science courses and the courses linked to its programs are loaded)."}
        c=r[0]
        terms=self._q("SELECT term,count(*) AS sections FROM sections WHERE course_code=%s GROUP BY term ORDER BY term",(code,))
        out={'found':True,'course_code':code,'title':c['title'],'credits':c['credits_as_listed'],'credits_min':c['credits_min'],'credits_max':c['credits_max'],
             'level':c['level'],'description':c['description'],'meets_with':c['meets_with'] or c['meets_with_text'],
             'meets_with_note':("Cross-listed: students cannot receive credit for both courses." if c['meets_with'] else None),
             'sections_listed_in':terms,'prerequisites':self.get_prerequisites(code)}
        if not terms: out['section_note']="No section is listed for this course in Fall 2026 or Spring 2027. That does not necessarily mean it is not offered."
        return _clean(out)

    def search_courses(self, query, level=None, limit=10):
        """Find courses by words in the title or description (or a course code prefix such as 'CSC'). level: 'undergraduate' or 'graduate'."""
        q=query.strip(); lim=max(1,min(int(limit),25)); args=[q]; lv=""
        if level in('undergraduate','graduate'): lv="AND level=%s"; args.append(level)
        rows=self._q(f"""SELECT course_code,title,credits_as_listed AS credits,level,
                 ts_rank(to_tsvector('english',title||' '||coalesce(description,'')),websearch_to_tsquery('english',%s)) AS rank
                 FROM courses WHERE to_tsvector('english',title||' '||coalesce(description,'')) @@ websearch_to_tsquery('english',%s) {lv}
                 ORDER BY rank DESC,course_code LIMIT {lim}""",[q,q]+args[1:])
        if not rows:
            like='%'+q+'%'
            rows=self._q(f"SELECT course_code,title,credits_as_listed AS credits,level,0 AS rank FROM courses WHERE (title ILIKE %s OR course_code ILIKE %s) {lv} ORDER BY course_code LIMIT {lim}",[like,like]+args[1:])
        for r in rows: r.pop('rank',None)
        return _clean({'query':q,'count':len(rows),'courses':rows})

    def find_sections(self, course_code=None, term=None, day=None, instructor=None, delivery=None, gen_ed_attribute=None, limit=40):
        """Class sections with their meeting times. Filters are optional: course_code, term ('Fall 2026'/'Spring 2027'),
        day (M T W R F S U or a name like 'Tuesday'), instructor (part of the name), delivery ('online'/'in person'),
        gen_ed_attribute (e.g. 'Culture and Society')."""
        w=[];a=[]
        code=norm_code(course_code) if course_code else None
        if code: w.append("s.course_code=%s");a.append(code)
        if term: w.append("s.term ILIKE %s");a.append(term)
        if instructor: w.append("s.instructor ILIKE %s");a.append('%'+instructor+'%')
        if delivery: w.append("s.delivery ILIKE %s");a.append('%online%' if 'on' in delivery.lower() and 'line' in delivery.lower() else '%ground%')
        if gen_ed_attribute: w.append("EXISTS (SELECT 1 FROM section_gen_ed_attributes g WHERE g.crn=s.crn AND g.attribute ILIKE %s)");a.append('%'+gen_ed_attribute+'%')
        if day:
            d=DAY_WORDS.get(str(day).strip().lower(),str(day).strip().upper()[:1])
            w.append("EXISTS (SELECT 1 FROM section_meetings m WHERE m.crn=s.crn AND m.days LIKE %s)");a.append('%'+d+'%')
        lim=max(1,min(int(limit),100))
        secs=self._q(f"""SELECT s.crn,s.term,s.course_code,s.course_title,s.credits,s.instructor,s.campus,s.schedule_type,s.delivery,
                                 s.calendar,s.part_of_term,s.start_date,s.end_date,s.linked,s.gen_ed_attributes
                         FROM sections s {'WHERE '+' AND '.join(w) if w else ''} ORDER BY s.term,s.course_code,s.crn LIMIT {lim}""",a)
        if secs:
            mt=self._q("SELECT crn,meeting_no,days,days_full,start_time,end_time,building,room FROM section_meetings WHERE crn = ANY(%s) ORDER BY crn,meeting_no",([s['crn'] for s in secs],))
            by={}
            for m in mt: by.setdefault(m['crn'],[]).append({k:m[k] for k in('days','days_full','start_time','end_time','building','room')})
            for s in secs: s['meetings']=by.get(s['crn'],[]); 
            for s in secs:
                if not s['meetings']: s['meeting_note']="No days or times listed (online or tutorial section)."
        out={'count':len(secs),'sections':secs,'terms_in_database':['Fall 2026','Spring 2027'],'note_seats':"Seat availability is not stored; check the live schedule."}
        if not secs and code: out['message']=f"No section of {code} is listed in Fall 2026 or Spring 2027 in the database. That does not necessarily mean it is not offered."
        return _clean(out)

    def get_calendar_dates(self, term=None, calendar='ground', part_of_term=None, keyword=None, on_or_after=None, limit=30):
        """Academic calendar events (deadlines, breaks, finals). calendar: 'ground' or 'online'. part_of_term e.g. '1','H1','H2','T1' (ground) or 'D3','D1','D2' (online).
        keyword filters the event text (e.g. 'withdraw'). on_or_after: 'YYYY-MM-DD'."""
        w=["calendar=%s"];a=[calendar]
        if term: w.append("term ILIKE %s");a.append(term)
        if part_of_term: w.append("part_of_term=%s");a.append(part_of_term.upper())
        if keyword: w.append("event ILIKE %s");a.append('%'+keyword+'%')
        if on_or_after: w.append("end_date >= %s");a.append(on_or_after)
        rows=self._q(f"SELECT term,calendar,part_of_term,part_label,event,start_date,end_date FROM academic_calendar WHERE {' AND '.join(w)} ORDER BY start_date,event LIMIT {max(1,min(int(limit),100))}",a)
        return _clean({'count':len(rows),'events':rows})

    def search_policy(self, query, audience=None, limit=4):
        """Search academic policy text (grading, transfer credit, repeating a course, probation, withdrawal...). audience: 'undergraduate' or 'graduate'."""
        w="";a=[query,query]
        if audience in('undergraduate','graduate'): w="AND source ILIKE %s";a.append(audience.capitalize()+'%')
        rows=self._q(f"""SELECT source,section,passage_no,text,ts_rank(tsv,websearch_to_tsquery('english',%s)) AS rank
                         FROM policy_passages WHERE tsv @@ websearch_to_tsquery('english',%s) {w} ORDER BY rank DESC LIMIT {max(1,min(int(limit),8))}""",a)
        for r in rows: r['text']=r['text'][:1800]; r.pop('rank',None)
        return _clean({'query':query,'count':len(rows),'passages':rows,'note':"Quote or summarise only these passages; if nothing relevant is found, say so and refer the student to their adviser."})

    def get_program_requirements(self, program, group=None):
        """Courses required by a program: 'Computer Science (B.S.)', 'Computer Science (M.S.)' or 'General Education (37 credits)', plus its non-course rules."""
        p=self._q("SELECT program_name FROM programs WHERE program_name ILIKE %s ORDER BY length(program_name) LIMIT 1",('%'+program+'%',))
        if not p: return {'found':False,'message':"Programs available: "+", ".join(r['program_name'] for r in self._q("SELECT program_name FROM programs"))}
        name=p[0]['program_name']; w="";a=[name]
        if group: w="AND (requirement_group ILIKE %s OR sub_group ILIKE %s)"; a+=['%'+group+'%']*2
        rows=self._q(f"SELECT requirement_group,sub_group,rule,group_credits,course_code,title_in_program_page AS title,credits_listed AS credits,alternative_set FROM program_requirements WHERE program=%s {w} ORDER BY row_id",a)
        groups={}
        for r in rows:
            k=(r['requirement_group'],r['sub_group']); g=groups.setdefault(k,{'group':r['requirement_group'],'sub_group':r['sub_group'],'rule':r['rule'],'group_credits':r['group_credits'],'courses':[]})
            g['courses'].append({x:r[x] for x in('course_code','title','credits','alternative_set')})
        rules=self._q("SELECT topic,rule_text FROM program_rules WHERE program=%s ORDER BY rule_id",(name,))
        return _clean({'found':True,'program':name,'groups':list(groups.values()),'rules':rules})

    # ------------------------------------------------------------------ student tools (use the logged-in student only)
    def get_my_profile(self):
        """Name, level, status, programs (major/minor/concentration/track), credits earned, credits in progress, credits still needed, class standing."""
        self._need_student()
        p=self._q("SELECT * FROM student_progress WHERE banner_id=%s",(self.banner_id,))
        if not p: return {'found':False}
        progs=self._q("SELECT program,program_type,program_detail FROM student_programs WHERE banner_id=%s ORDER BY sp_id",(self.banner_id,))
        p=p[0]; p['programs']=progs
        p['semesters_note']="Entry term is given; semester number is not stored."
        if p['status']=='admitted_not_started': p['note']="Admitted, has not started classes yet."
        if any(x['program_type']=='minor' for x in progs): p['minor_note']="Minor requirements outside Computer Science are not in the database."
        return _clean(p)

    def get_my_courses(self, status=None, term=None):
        """The student's transcript. status: completed, in_progress, failed, withdrawn, transfer."""
        self._need_student(); w=["banner_id=%s"];a=[self.banner_id]
        if status: w.append("status=%s");a.append(status)
        if term: w.append("term ILIKE %s");a.append(term)
        rows=self._q(f"""SELECT sc.course_code,c.title,sc.term,sc.grade,sc.status,sc.credits FROM student_courses sc JOIN courses c USING(course_code)
                         WHERE {' AND '.join(w)} ORDER BY sc.sc_id""",a)
        return _clean({'count':len(rows),'courses':rows})

    def check_eligibility(self, course_code):
        """Has the logged-in student met the prerequisites of a course? Reports facts per option; courses in progress do NOT count as completed.
        status: 'no_prerequisites' | 'met' | 'met_if_taken_concurrently' (the missing course may be taken in the same term) | 'not_met' | 'cannot_verify' (a placement/permission/standing condition decides)."""
        self._need_student(); code=norm_code(course_code)
        c=self._q("SELECT title FROM courses WHERE course_code=%s",(code,))
        if not c: return {'found':False,'course_code':code}
        hist=self._q("SELECT term,grade,status FROM student_courses WHERE banner_id=%s AND course_code=%s ORDER BY sc_id",(self.banner_id,code))
        mine={r['course_code']:r['status'] for r in self._q("SELECT course_code,status FROM student_courses WHERE banner_id=%s ORDER BY sc_id",(self.banner_id,))}
        best={}
        rank={'completed':3,'transfer':3,'in_progress':2,'failed':1,'withdrawn':1}
        for r in self._q("SELECT course_code,status FROM student_courses WHERE banner_id=%s",(self.banner_id,)):
            if rank[r['status']]>rank.get(best.get(r['course_code']),0): best[r['course_code']]=r['status']
        pre=self.get_prerequisites(code); options=[];any_met=False;any_conc=False;any_cond=False
        for o in pre['prerequisites']:
            items=[];met=True;conc_ok=True;has_cond=False
            for it in o['all_of']:
                if 'course' in it:
                    st=best.get(it['course']); ok=st in('completed','transfer'); conc=bool(it.get('may_be_taken_concurrently'))
                    items.append({'course':it['course'],'title':it['title'],'met':ok,'student_status':st or 'not taken',**({'may_be_taken_concurrently':True} if conc else {})})
                    met&=ok; conc_ok&=(ok or conc)
                else:
                    items.append({'condition':it['condition'],'met':None,'student_status':'cannot be checked from the transcript'}); has_cond=True; met=False; conc_ok=False
            any_met|=met; any_conc|=(conc_ok and not met); any_cond|=has_cond
            options.append({'option':o['option'],'all_of':items,'option_met':met})
        status=('no_prerequisites' if not options else 'met' if any_met else 'met_if_taken_concurrently' if any_conc
                else 'cannot_verify' if any_cond else 'not_met')
        co=[{'course':x['course'],'student_status':best.get(x['course'],'not taken')} for o in pre['corequisites']+pre['pre_or_corequisites'] for x in o['all_of'] if 'course' in x]
        return _clean({'found':True,'course_code':code,'title':c[0]['title'],'prerequisite_status':status,'options':options,'corequisites':co,
                       'student_history_for_this_course':hist,'already_passed':best.get(code) in('completed','transfer'),
                       'how_to_read':"'met' = every item of at least one option is completed or transferred. In-progress courses are not counted."})

    def get_my_requirements(self):
        """For the logged-in student's program(s): each requirement group with the student's status for each course
        (completed / transfer / in_progress / not_passed / not_taken), plus credits earned and credits still needed. Facts only."""
        self._need_student()
        prog=self._q("SELECT program,program_type,program_detail FROM student_programs WHERE banner_id=%s",(self.banner_id,))
        majors=[p['program'] for p in prog if p['program_type'] in('major','general_education') and p['program']]
        detail={p['program_type']:p['program_detail'] for p in prog if p['program_type'] in('concentration','track')}
        st={}
        rank={'completed':3,'transfer':3,'in_progress':2,'failed':1,'withdrawn':1}
        for r in self._q("SELECT course_code,status FROM student_courses WHERE banner_id=%s",(self.banner_id,)):
            if rank[r['status']]>rank.get(st.get(r['course_code']),0): st[r['course_code']]=r['status']
        label=lambda s:{'completed':'completed','transfer':'transfer','in_progress':'in_progress','failed':'not_passed','withdrawn':'not_passed'}.get(s,'not_taken')
        out=[]
        for pname in dict.fromkeys(majors):
            rows=self._q("SELECT requirement_group,sub_group,rule,group_credits,course_code,title_in_program_page AS title,credits_listed AS credits,alternative_set FROM program_requirements WHERE program=%s ORDER BY row_id",(pname,))
            is_ge=pname.startswith('General Education'); groups={}
            for r in rows:
                g=r['requirement_group']
                if g.startswith('Concentration:') and g!='Concentration: '+(detail.get('concentration') or ''): continue
                if r['sub_group'] and g=='Specializations' and r['sub_group']!=detail.get('track'): continue
                k=(g,r['sub_group']); G=groups.setdefault(k,{'group':g,'sub_group':r['sub_group'],'rule':r['rule'],'group_credits':r['group_credits'],'courses':[]})
                s=label(st.get(r['course_code']))
                if is_ge and s=='not_taken': continue    # Gen Ed: list only what the student has taken from each area
                G['courses'].append({'course_code':r['course_code'],'title':r['title'],'credits':r['credits'],'status':s,'alternative_set':r['alternative_set']})
            out.append({'program':pname,'groups':[g for g in groups.values() if g['courses'] or not is_ge]})
        prog_row=self.get_my_profile()
        notes=[]
        if 'concentration' not in detail and any(p['program']=='Computer Science (B.S.)' for p in prog): notes.append("No concentration declared yet, so no concentration courses are listed.")
        if any(p['program_type']=='minor' for p in prog): notes.append("Minor requirements outside Computer Science are not in the database.")
        notes.append("Gen Ed lists show only the courses the student has taken; choose-one rules and pathway rules are in get_program_requirements.")
        return _clean({'student_progress':{k:prog_row[k] for k in('credits_earned','credits_in_progress','credits_required','credits_remaining','class_standing')},
                       'programs':out,'notes':notes})

def login(banner_id, conn=None):
    """Look up a Banner ID. Returns an AdvisorTools bound to that student, or None if it is not found."""
    conn=conn or connect()
    with conn.cursor() as c:
        c.execute("SELECT 1 FROM students WHERE banner_id=%s",(str(banner_id).strip().upper(),)); ok=c.fetchone()
    return AdvisorTools(conn,str(banner_id).strip().upper()) if ok else None

def general_tools(conn=None):
    """Tools that need no login (course, section, calendar and policy questions)."""
    return AdvisorTools(conn or connect(),None)
