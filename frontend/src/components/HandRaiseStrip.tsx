import { useTranslation } from 'react-i18next'

interface HandRaiseStripProps {
  canSpeak: boolean
  handPending: boolean
  lockHolder: string | null
  onRaiseHand: () => void
  onReleaseHand: () => void
}

export default function HandRaiseStrip({ canSpeak, handPending, lockHolder, onRaiseHand, onReleaseHand }: HandRaiseStripProps) {
  const { t } = useTranslation('common')
  return (
    <div className="hand-raise-strip">
      {canSpeak ? (
        <div className="floor-status has-floor">
          <span>{t('handRaise.youHaveFloor')}</span>
          <button className="btn-release" onClick={onReleaseHand}>
            {t('handRaise.releaseFloor')}
          </button>
        </div>
      ) : handPending ? (
        <div className="floor-status pending">
          <button className="btn-raise btn-pending" disabled>
            <div className="btn-spinner" />
            {t('handRaise.requesting')}
          </button>
        </div>
      ) : lockHolder ? (
        <div className="floor-status waiting">
          <span>{t('handRaise.hasFloor', { name: lockHolder })}</span>
          <button className="btn-raise" onClick={onRaiseHand}>{t('handRaise.takeOver')}</button>
        </div>
      ) : (
        <div className="floor-status open">
          <button className="btn-raise" onClick={onRaiseHand}>{t('handRaise.requestFloor')}</button>
        </div>
      )}
    </div>
  )
}
