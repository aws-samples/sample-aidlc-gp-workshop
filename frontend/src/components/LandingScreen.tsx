import { useTranslation, Trans } from 'react-i18next'
import LocaleSelector from './LocaleSelector'
import './LandingScreen.css'

export default function LandingScreen({ onStart }: { onStart: () => void }) {
  const { t } = useTranslation('landing')
  return (
    <div className="landing-screen">
      <div className="landing-locale-selector">
        <LocaleSelector />
      </div>
      <div className="landing-content">
        <h1 className="landing-title">
          <span className="gp-red">{t('common:gp')}</span> {t('title')}
        </h1>
        <div className="landing-description">
          <p><Trans i18nKey="description.p1" ns="landing" components={{ strong: <strong /> }} /></p>
          <p><Trans i18nKey="description.p2" ns="landing" components={{ strong: <strong /> }} /></p>
          <p><Trans i18nKey="description.p3" ns="landing" components={{ strong: <strong /> }} /></p>
          <p><Trans i18nKey="description.p4" ns="landing" components={{ strong: <strong /> }} /></p>
          <div className="landing-flow">
            <div className="landing-flow-item">
              <span className="landing-flow-icon">{'\uD83D\uDCC8'}</span>
              <span className="landing-flow-label">{t('flow.raceData')}</span>
            </div>
            <span className="landing-flow-arrow">{'\u279C'}</span>
            <div className="landing-flow-item">
              <span className="landing-flow-icon">{'\u2699\uFE0F'}</span>
              <span className="landing-flow-label">{t('flow.yourProduct')}</span>
            </div>
            <span className="landing-flow-arrow">{'\u279C'}</span>
            <div className="landing-flow-item">
              <span className="landing-flow-icon">{'\uD83C\uDFC1'}</span>
              <span className="landing-flow-label">{t('flow.raceStrategy')}</span>
            </div>
          </div>
        </div>
        <div className="landing-steps">
          <div className="landing-step">
            <span className="landing-step-num">1</span>
            <span>{t('steps.step1')}</span>
          </div>
          <div className="landing-step">
            <span className="landing-step-num">2</span>
            <span>{t('steps.step2')}</span>
          </div>
          <div className="landing-step">
            <span className="landing-step-num">3</span>
            <span>{t('steps.step3')}</span>
          </div>
        </div>
        <button className="landing-start-btn" onClick={onStart}>
          {t('start')}
        </button>
      </div>
    </div>
  )
}
