-- Credits earned count only completed and transfer courses.
CREATE OR REPLACE VIEW student_progress AS
SELECT s.banner_id, s.first_name, s.last_name, s.level, s.status, s.entry_term,
  COALESCE(SUM(c.credits) FILTER (WHERE c.status IN ('completed','transfer')),0) AS credits_earned,
  COALESCE(SUM(c.credits) FILTER (WHERE c.status = 'in_progress'),0)             AS credits_in_progress,
  CASE WHEN s.level='graduate' THEN 30 ELSE 120 END                              AS credits_required,
  CASE WHEN s.level='graduate' THEN 30 ELSE 120 END
    - COALESCE(SUM(c.credits) FILTER (WHERE c.status IN ('completed','transfer')),0) AS credits_remaining,
  CASE WHEN s.level='graduate' THEN NULL
       WHEN COALESCE(SUM(c.credits) FILTER (WHERE c.status IN ('completed','transfer')),0) >= 87 THEN 'Senior'
       WHEN COALESCE(SUM(c.credits) FILTER (WHERE c.status IN ('completed','transfer')),0) >= 57 THEN 'Junior'
       WHEN COALESCE(SUM(c.credits) FILTER (WHERE c.status IN ('completed','transfer')),0) >= 27 THEN 'Sophomore'
       ELSE 'Freshman' END AS class_standing
FROM students s LEFT JOIN student_courses c USING (banner_id)
GROUP BY s.banner_id;

-- Which prerequisite OPTIONS has this student fully met? (completed or transfer only)
CREATE OR REPLACE VIEW student_option_status AS
SELECT s.banner_id, r.course_code, r.requirement_type, r.option_no,
  bool_and(r.item_type='course' AND EXISTS (
     SELECT 1 FROM student_courses sc WHERE sc.banner_id=s.banner_id
       AND sc.course_code=r.required_course AND sc.status IN ('completed','transfer'))) AS option_met
FROM students s CROSS JOIN course_requirements r
WHERE r.requirement_type='prerequisite'
GROUP BY s.banner_id, r.course_code, r.requirement_type, r.option_no;
