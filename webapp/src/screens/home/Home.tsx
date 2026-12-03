import type { JSX } from 'preact';
import { getHousehold, getMe, useResource, type HouseholdOut } from '../../api';
import { hasRoute } from '../../routes';
import { formatDay, plural } from '../../shell/format';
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
    plants.healthy && `${plants.healthy} healthy`,
    plants.stressed && `${plants.stressed} stressed`,
    plants.critical && `${plants.critical} critical`,
  ]
    .filter(Boolean)
    .join(', ');
  return (
    <>
      <div class="home-grid">
        <Figure value={plants.total} label={plants.total === 1 ? 'plant' : 'plants'} detail={status} />
        <Figure
          value={data.due_today}
          label="due today"
          detail={data.must_do_today ? `${data.must_do_today} must be done today` : undefined}
        />
        <Figure value={data.attention} label="need attention" />
        <Figure
          value={data.next_care_day ? formatDay(data.next_care_day) : 'None'}
          label="next care day"
          detail={data.next_care_day ? plural(data.next_care_day_plant_count, 'plant') : undefined}
        />
      </div>
      <div class="home-notes">
        {data.report_unseen && <p class="home-note">A new monthly report is ready.</p>}
        {data.missing_facts > 0 && (
          <p class="home-note">{plural(data.missing_facts, 'fact')} missing about your plants.</p>
        )}
        {!data.location_set && <p class="home-note">The household location is not set yet.</p>}
      </div>
    </>
  );
}

export function Home(): JSX.Element {
  const me = useResource(getMe);
  const household = useResource(getHousehold);
  const greeting = me.data ? `Hi, ${me.data.member.display_name}` : 'PlantNurse';
  return (
    <main>
      <div class="home-header">
        <h1>{greeting}</h1>
        {me.data && <span class="home-role">{me.data.is_admin ? 'Admin' : 'Helper'}</span>}
      </div>
      {household.status === 'loading' && !household.data && <Loading />}
      {household.status === 'error' && <ErrorState error={household.error} onRetry={household.reload} />}
      {household.data && household.data.plants.total === 0 && household.data.rooms === 0 ? (
        <EmptyState title="No plants yet" hint="Send a photo of a plant to the bot to add it." />
      ) : (
        household.data && <Summary data={household.data} />
      )}
      <div class="list">
        <ListRow title="Rooms" subtitle="Room map and windows" href="/rooms" trailing="›" />
        {hasRoute('/dashboard') && <ListRow title="Dashboard" subtitle="Today and what is coming" href="/dashboard" trailing="›" />}
      </div>
    </main>
  );
}
