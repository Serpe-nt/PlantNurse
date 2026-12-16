import type { JSX } from 'preact';
import { getHousehold, getMe, useResource, type HouseholdOut } from '../../api';
import { hasRoute } from '../../routes';
import { t, tn } from '../../i18n';
import { formatDay } from '../../shell/format';
import { ListRow } from '../../ui/ListRow';
import { EmptyState, ErrorState, Loading } from '../../ui/States';
import './home.css';

function Figure({ value, label, detail }: { value: number | string; label: string; detail?: string }): JSX.Element {
  return (
    <div class="card">
      <span class="home-figure">{value}</span>
      <span class="home-label">{label}</span>
      {detail && <span class="home-detail">{detail}</span>}
    </div>
  );
}

function Summary({ data }: { data: HouseholdOut }): JSX.Element {
  const { plants } = data;
  // Status is written out, never colour alone.
  const status = [
    plants.healthy && t('home.healthy', { count: plants.healthy }),
    plants.stressed && t('home.stressed', { count: plants.stressed }),
    plants.critical && t('home.critical', { count: plants.critical }),
  ]
    .filter(Boolean)
    .join(', ');
  return (
    <>
      <div class="home-grid">
        <Figure value={plants.total} label={tn('home.plantsLabel', plants.total)} detail={status} />
        <Figure
          value={data.due_today}
          label={t('home.dueToday')}
          detail={data.must_do_today ? t('home.mustToday', { count: data.must_do_today }) : undefined}
        />
        <Figure value={data.attention} label={t('home.needAttention')} />
        <Figure
          value={data.next_care_day ? formatDay(data.next_care_day) : t('home.none')}
          label={t('home.nextCareDay')}
          detail={data.next_care_day ? tn('plant.count', data.next_care_day_plant_count) : undefined}
        />
      </div>
      <div class="home-notes">
        {data.report_unseen && <p class="home-note">{t('home.reportReady')}</p>}
        {data.missing_facts > 0 && (
          <p class="home-note">{tn('home.missingFacts', data.missing_facts)}</p>
        )}
        {!data.location_set && <p class="home-note">{t('home.noLocation')}</p>}
      </div>
    </>
  );
}

export function Home(): JSX.Element {
  const me = useResource(getMe);
  const household = useResource(getHousehold);
  const greeting = me.data ? t('home.hi', { name: me.data.member.display_name }) : 'PlantNurse';
  return (
    <main>
      <div class="home-header">
        <h1>{greeting}</h1>
        {me.data && <span class="home-role">{t(me.data.is_admin ? 'home.admin' : 'home.helper')}</span>}
      </div>
      {household.status === 'loading' && !household.data && <Loading />}
      {household.status === 'error' && <ErrorState error={household.error} onRetry={household.reload} />}
      {household.data && household.data.plants.total === 0 && household.data.rooms === 0 ? (
        <EmptyState title={t('home.noPlants')} hint={t('home.noPlantsHint')} />
      ) : (
        household.data && <Summary data={household.data} />
      )}
      <div class="list">
        <ListRow title={t('home.rooms')} subtitle={t('home.roomsSub')} href="/rooms" trailing="›" />
        {hasRoute('/dashboard') && <ListRow title={t('home.dashboard')} subtitle={t('home.dashboardSub')} href="/dashboard" trailing="›" />}
      </div>
    </main>
  );
}
