import { useTranslation } from 'react-i18next'
import LocaleSelector from './LocaleSelector'

interface Props {
  onAdmin: () => void
}

export default function GamePausedScreen({ onAdmin }: Props) {
  const { t } = useTranslation('leaderboard')
  return (
    <div className="game-paused-screen" role="alert" aria-live="assertive">
      <div className="game-paused-locale-selector">
        <LocaleSelector />
      </div>
      <div className="game-paused-content">
        <div className="game-paused-flag" aria-hidden="true" />
        <h1 className="game-paused-title">{t('gamePaused.title')}</h1>
        <p className="game-paused-subtitle">{t('gamePaused.subtitle')}</p>
      </div>
      {/* Admin escape hatch: the overlay hides the normal Admin entry point,
          so the admin must always be able to reach the portal to unlock. */}
      <button className="game-paused-admin-link" onClick={onAdmin}>
        {t('teamSelect.admin')}
      </button>
    </div>
  )
}
