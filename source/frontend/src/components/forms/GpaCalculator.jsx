import { useState } from 'react'

const gradeOptions = [
  'A',
  'A-',
  'B+',
  'B',
  'B-',
  'C+',
  'C',
  'C-',
  'D',
  'F'
]

const GpaCalculator = ({ onCalculate, isLoading }) => {
  const [courses, setCourses] = useState([
    { name: 'Algorithms', credits: 3, grade: 'A' },
    { name: 'Data Science', credits: 4, grade: 'B+' }
  ])
  // CSV import moved to the GPA page. This component is now focused only on
  // editing a list of courses and submitting them for a single student.

  const handleChange = (index, field, value) => {
    setCourses((prev) => prev.map((course, idx) => (idx === index ? { ...course, [field]: value } : course)))
  }

  const addCourse = () => {
    setCourses((prev) => [...prev, { name: '', credits: 3, grade: 'B' }])
  }

  const removeCourse = (index) => {
    setCourses((prev) => prev.filter((_, idx) => idx !== index))
  }

  const handleSubmit = (event) => {
    event.preventDefault()
    onCalculate(courses)
  }

  // No file handlers here anymore.

  return (
    <form onSubmit={handleSubmit} className="glass-card rounded-3xl p-6 space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold">GPA Calculator</h3>
          <p className="text-sm text-slate-300">Update subjects, credits, and grades to compute cumulative GPA.</p>
        </div>
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={addCourse}
            className="px-3 py-2 rounded-lg text-sm bg-white/10 hover:bg-white/20"
          >
            Add Subject
          </button>
        </div>
      </div>
      <div className="space-y-4">
        {courses.map((course, index) => (
          <div key={index} className="grid md:grid-cols-4 gap-4 items-center bg-white/5 rounded-2xl p-4">
            <input
              type="text"
              placeholder="Course name"
              value={course.name}
              onChange={(event) => handleChange(index, 'name', event.target.value)}
              className="rounded-xl bg-white/10 px-3 py-2 focus:outline-none"
              required
            />
            <input
              type="number"
              min="0.5"
              step="0.5"
              value={course.credits}
              onChange={(event) => handleChange(index, 'credits', Number(event.target.value))}
              className="rounded-xl bg-white/10 px-3 py-2 focus:outline-none"
              required
            />
            <select
              value={course.grade}
              onChange={(event) => handleChange(index, 'grade', event.target.value)}
              className="rounded-xl bg-white/10 px-3 py-2 focus:outline-none"
              required
            >
              {gradeOptions.map((grade) => (
                <option key={grade} value={grade}>
                  {grade}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => removeCourse(index)}
              className="text-sm text-rose-400 hover:text-rose-200"
            >
              Remove
            </button>
          </div>
        ))}
      </div>
      <button
        type="submit"
        disabled={isLoading}
        className="w-full py-3 rounded-xl bg-neon-600 text-slate-900 font-semibold"
      >
        {isLoading ? 'Calculating...' : 'Calculate GPA'}
      </button>
      {isLoading && (
        <div className="w-full h-2 bg-white/10 rounded-full overflow-hidden">
          <div className="h-full w-full bg-neon-600 animate-pulse" />
        </div>
      )}
    </form>
  )
}

export default GpaCalculator
