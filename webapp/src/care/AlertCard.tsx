import type { JSX } from 'preact';
import { t } from '../i18n';
import { Link } from '../shell/router';
import type { CareActions } from './actions';
import { ALERT_LABEL } from './labels';
import { formatWhen } from './time';
import type { AlertOut } from './types';

export function AlertCard({ alert, actions, timeZone, showPlant = true }: { alert: AlertOut; actions: CareActions; timeZone?: string | undefined; showPlant?: boolean }): JSX.Element {
  return (
    <section class="card alert" role="alert">
      <p class="alert-title">
        {ALERT_LABEL[alert.kind]}
        {showPlant && alert.plant && (
          <>
            {' · '}
            <Link href={`/plants/${alert.plant.plant_id}`}>{alert.plant.nickname}</Link>
          </>
        )}
      </p>
      {alert.acknowledged_by && alert.acknowledged_at ? (
        <p class="hint">
          {t('care.acknowledgedBy', { name: alert.acknowledged_by.display_name, time: formatWhen(alert.acknowledged_at, timeZone) })}
        </p>
      ) : (
        <button type="button" class="button secondary" disabled={actions.busy} onClick={() => void actions.acknowledge(alert.nudge_id)}>
          {t('care.acknowledge')}
        </button>
      )}
    </section>
  );
}
