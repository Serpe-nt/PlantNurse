// Compile-time proof that every closed union the screens look up by code has a catalog text: a missing key
// makes this file fail to type-check. (A new task kind, status or compass point needs its key in en.ts and uk.ts.)
import type { ReadingMeaning, SpotKind, TaskKind } from '../care/types';
import type { Compass8 } from '../geometry/frame';
import type { Key } from './index';

type Covered<Prefix extends string, Code extends string> = [Exclude<`${Prefix}.${Code}`, Key>] extends [never] ? true : never;

export const COVERAGE: [
  Covered<'kind', TaskKind>,
  Covered<'meaning', ReadingMeaning>,
  Covered<'status', 'healthy' | 'stressed' | 'critical'>,
  Covered<'alert', 'frost' | 'heat' | 'gust' | 'overdue_trouble' | 'pests_nearby'>,
  Covered<'attention', 'critical' | 'stressed' | 'overdue' | 'urgent_alert' | 'risk'>,
  Covered<'action', 'water' | 'check_first' | 'skip' | 'alert'>,
  Covered<'feed', 'full' | 'half' | 'held'>,
  Covered<'band', 'too_dark' | 'low' | 'good' | 'very_bright'>,
  Covered<'unavail', 'no_location' | 'no_placement' | 'not_computed' | 'computing' | 'service_unavailable' | 'outdoor'>,
  Covered<'spot', SpotKind>,
  Covered<'compass', Compass8>,
  Covered<'dash.cond', 'clear' | 'partly_cloudy' | 'overcast'>,
  Covered<'err', 'expired' | 'notMember' | 'adminOnly' | 'rateLimited' | 'network' | 'server'>,
] = [true, true, true, true, true, true, true, true, true, true, true, true, true];
