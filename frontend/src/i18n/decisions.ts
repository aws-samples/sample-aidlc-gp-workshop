/**
 * Returns translated decision point data for display.
 * English canonical values are always used for DDB storage —
 * this provides display-only translations.
 */
import i18n from '../i18n'
import { DECISION_POINTS, PIT_STOP_LABELS, type DecisionPoint } from '../data/raceData'

export function getTranslatedDecisionPoints(): DecisionPoint[] {
  const t = i18n.getFixedT(i18n.language, 'spec')

  const narrativeKeys = [
    'narratives.riskProfile',
    'narratives.pitStopBudget',
    'narratives.weatherGamble',
    'narratives.strategicPriorities',
    'narratives.implementationApproach',
    'narratives.codingMethodology',
  ]

  const topicKeys = [
    'topics.riskProfile',
    'topics.pitStopBudget',
    'topics.weatherGamble',
    'topics.strategicPriorities',
    'topics.implementationApproach',
    'topics.codingMethodology',
  ]

  const optionSets: (string[] | null)[] = [
    null, // slider — no card options
    t('options.pitStop', { returnObjects: true }) as string[],
    null, // slider — no card options
    t('options.priorities', { returnObjects: true }) as string[],
    t('options.approach', { returnObjects: true }) as string[],
    t('options.methodology', { returnObjects: true }) as string[],
  ]

  const descSets: (string[] | null)[] = [
    null,
    null,
    null,
    null,
    t('options.approachDesc', { returnObjects: true }) as string[],
    t('options.methodologyDesc', { returnObjects: true }) as string[],
  ]

  const sliderLabelSets: (Record<number, string> | null)[] = [
    (() => {
      const labels = t('sliderLabels.risk', { returnObjects: true }) as Record<string, string>
      const result: Record<number, string> = {}
      for (const [k, v] of Object.entries(labels)) result[Number(k)] = v
      return result
    })(),
    null,
    (() => {
      const labels = t('sliderLabels.weather', { returnObjects: true }) as Record<string, string>
      const result: Record<number, string> = {}
      for (const [k, v] of Object.entries(labels)) result[Number(k)] = v
      return result
    })(),
    null,
    null,
    null,
  ]

  return DECISION_POINTS.map((dp, i) => ({
    ...dp,
    narrative: t(narrativeKeys[i]),
    topic: t(topicKeys[i]),
    options: optionSets[i] ?? dp.options,
    optionDescriptions: descSets[i] ?? dp.optionDescriptions,
    sliderLabels: sliderLabelSets[i] ?? dp.sliderLabels,
    multiSelectNote: i === 4 ? t('options.multiSelectNote') : dp.multiSelectNote,
  }))
}

export function getTranslatedPitLaneLabels(): string[] {
  const t = i18n.getFixedT(i18n.language, 'spec')
  const labels = t('pitLaneLabels', { returnObjects: true })
  return Array.isArray(labels) ? labels as string[] : PIT_STOP_LABELS
}
