import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'

import enCommon from './locales/en/common.json'
import enLanding from './locales/en/landing.json'
import enSpec from './locales/en/spec.json'
import enBuild from './locales/en/build.json'
import enLeaderboard from './locales/en/leaderboard.json'

import koCommon from './locales/ko/common.json'
import koLanding from './locales/ko/landing.json'
import koSpec from './locales/ko/spec.json'
import koBuild from './locales/ko/build.json'
import koLeaderboard from './locales/ko/leaderboard.json'

import jaCommon from './locales/ja/common.json'
import jaLanding from './locales/ja/landing.json'
import jaSpec from './locales/ja/spec.json'
import jaBuild from './locales/ja/build.json'
import jaLeaderboard from './locales/ja/leaderboard.json'

import zhCommon from './locales/zh/common.json'
import zhLanding from './locales/zh/landing.json'
import zhSpec from './locales/zh/spec.json'
import zhBuild from './locales/zh/build.json'
import zhLeaderboard from './locales/zh/leaderboard.json'

const LOCALE_KEY = 'gpgame_locale'

function detectLocale(): string {
  const params = new URLSearchParams(window.location.search)
  const urlLang = params.get('lang')
  if (urlLang && ['en', 'ko', 'ja', 'zh'].includes(urlLang)) {
    localStorage.setItem(LOCALE_KEY, urlLang)
    return urlLang
  }

  const stored = localStorage.getItem(LOCALE_KEY)
  if (stored && ['en', 'ko', 'ja', 'zh'].includes(stored)) return stored

  const nav = navigator.language.split('-')[0]
  if (['ko', 'ja', 'zh'].includes(nav)) return nav

  return 'en'
}

i18n
  .use(initReactI18next)
  .init({
    resources: {
      en: { common: enCommon, landing: enLanding, spec: enSpec, build: enBuild, leaderboard: enLeaderboard },
      ko: { common: koCommon, landing: koLanding, spec: koSpec, build: koBuild, leaderboard: koLeaderboard },
      ja: { common: jaCommon, landing: jaLanding, spec: jaSpec, build: jaBuild, leaderboard: jaLeaderboard },
      zh: { common: zhCommon, landing: zhLanding, spec: zhSpec, build: zhBuild, leaderboard: zhLeaderboard },
    },
    lng: detectLocale(),
    fallbackLng: 'en',
    defaultNS: 'common',
    ns: ['common', 'landing', 'spec', 'build', 'leaderboard'],
    interpolation: { escapeValue: false },
  })

export function setLocale(lang: string) {
  i18n.changeLanguage(lang)
  localStorage.setItem(LOCALE_KEY, lang)
}

export function getLocale(): string {
  return i18n.language
}

export default i18n
