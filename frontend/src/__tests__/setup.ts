import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'

import enCommon from '../locales/en/common.json'
import enLanding from '../locales/en/landing.json'
import enSpec from '../locales/en/spec.json'
import enBuild from '../locales/en/build.json'
import enLeaderboard from '../locales/en/leaderboard.json'

i18n.use(initReactI18next).init({
  resources: {
    en: { common: enCommon, landing: enLanding, spec: enSpec, build: enBuild, leaderboard: enLeaderboard },
  },
  lng: 'en',
  fallbackLng: 'en',
  defaultNS: 'common',
  ns: ['common', 'landing', 'spec', 'build', 'leaderboard'],
  interpolation: { escapeValue: false },
})
