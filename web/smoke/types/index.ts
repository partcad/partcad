import type { Repository, Stage } from './check.js'
import { createRepository, createStore } from '@partcad/core'
import { createStage } from '@partcad/core/stage'
import { styles } from '@partcad/core/styles'
import { PartcadViewer } from '@partcad/elements/viewer'

const repository: Repository = createRepository({ src: 'partcad.json' })
const text: string = styles + createStore({ a: 1 }).get().a.toFixed()
const stage: typeof createStage extends (...args: never[]) => Promise<Stage>
  ? true
  : false = true
const viewer: HTMLElement = new PartcadViewer()

export { repository, stage, text, viewer }
