import { useTranslation } from 'react-i18next'
import { setLocale } from '../i18n'

const LOCALES = [
  { code: 'en', label: 'EN' },
  { code: 'ko', label: '한' },
  { code: 'ja', label: '日' },
  { code: 'zh', label: '中' },
]

export default function LocaleSelector() {
  const { i18n } = useTranslation()

  return (
    <div className="locale-selector">
      {LOCALES.map(({ code, label }) => (
        <button
          key={code}
          className={`locale-btn ${i18n.language === code ? 'active' : ''}`}
          onClick={() => setLocale(code)}
        >
          {label}
        </button>
      ))}
    </div>
  )
}
