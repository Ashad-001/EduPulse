import { useState } from 'react'
import toast from 'react-hot-toast'

const initialState = {
  attendance: 85,
  quiz_score: 78,
  assignment_score: 82,
  midterm_score: 80,
}

const PredictionForm = ({ onPredict }) => {
  const [form, setForm] = useState(initialState)
  const [isSubmitting, setIsSubmitting] = useState(false)

  const handleChange = (event) => {
    const { name, value } = event.target
    setForm((prev) => ({ ...prev, [name]: value.trim() === '' ? NaN : Number(value) }))
  }

  const handleSubmit = async (event) => {
    event.preventDefault()
    if (Object.keys(initialState).some((key) =>
      typeof form[key] !== 'number' || !Number.isFinite(form[key]) || form[key] < 0 || form[key] > 100)) {
      toast.error('All four inputs must be finite numbers between 0 and 100.')
      return
    }
    setIsSubmitting(true)
    try {
      await onPredict(form)
    } catch (error) {
      toast.error(error.response?.data?.detail || 'Prediction failed. Check inputs and model availability.')
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <form onSubmit={handleSubmit} className="glass-card rounded-3xl p-6 space-y-5">
      <div>
        <h3 className="text-lg font-semibold">Predict Final Grade</h3>
        <p className="text-sm text-slate-300">Estimate the final course grade before the final exam using the four scores available now.</p>
      </div>
      <div className="grid md:grid-cols-2 gap-5">
        {Object.keys(form).map((key) => (
          <label key={key} className="space-y-2 text-sm">
            <div className="flex justify-between text-xs uppercase tracking-widest text-slate-400">
              <span>{key.replace('_', ' ')}</span>
              <span>{form[key]}%</span>
            </div>
            <input
              type="range"
              min="0"
              max="100"
              step="any"
              name={key}
              value={form[key]}
              onChange={handleChange}
              className="w-full accent-primary-500"
            />
          </label>
        ))}
      </div>
      <button
        type="submit"
        disabled={isSubmitting}
        className="w-full py-3 rounded-xl bg-primary-600 hover:bg-primary-500 transition-all font-semibold"
      >
        {isSubmitting ? 'Predicting...' : 'Predict Grade'}
      </button>
      {isSubmitting && (
        <div className="w-full h-2 bg-white/10 rounded-full overflow-hidden">
          <div className="h-full w-full bg-primary-500 animate-pulse" />
        </div>
      )}
    </form>
  )
}

export default PredictionForm
