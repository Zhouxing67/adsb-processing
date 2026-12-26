import { useState } from 'react';
import { Crosshair, PushPin, PushPinSlash } from '@phosphor-icons/react';
import { useHotkeys } from '@tanstack/react-hotkeys';
import type { StemItem } from '@/api/types';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { Table, TableBody, TableRow, TableCell, TableHead, TableHeader, TableActions,
  TableActionCell, TableActionHead } from '@/components/ui/table';
import { DataTableContainer, IconActionButton, PaginationFooter, TablePagination } from '@/components/ui/workbench-shell';
import { formatFlightLabel } from '@/domain/features';
import { MOVEMENT_LABELS } from '@/domain/palette';
import { FlightStartTimeCell } from '@/features/flights/FlightCatalogueCells';
import { SurfaceDetailsButton } from '@/features/flights/SurfaceDetailsButton';
import { useFlightCatalogue } from '@/features/flights/useFlightCatalogue';
import { useMapEntries } from '@/features/map/useMapEntries';
import { DetailViewHeader, SubviewCountCell } from '@/features/shared/TableSubview';
import { shortcut } from '@/features/shared/inspectionShortcuts';
import { mapActions } from '@/state/map/mapActions';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { showStemDetail, type StemDetail } from '@/state/routes/useStemMode';
import type { Stems } from './StemWorkspace';

export function StemDetailPanel({ item, detail, stems, onOpenDetail }: {
  item: StemItem;
  detail: StemDetail;
  stems: Stems;
  onOpenDetail(key: string): void;
}) {
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const flights = detail.view === 'flights';
  const back = () => showStemDetail(detail.routeId ? { id: item.stem_id, view: 'routes' } : null);
  useHotkeys([shortcut('back', back)], { scope: 'stems' });
  const samples = useFlightCatalogue({
    stem_id: detail.routeId ? undefined : item.stem_id, route_id: detail.routeId,
    reference_only: true, page, page_size: size, sort_by: 'start_time', sort_dir: 'desc',
  }, setPage, { enabled: flights });
  const { pinFlight } = useMapEntries();
  const pinned = useMapLayerStore(store => store.flightsLayer.entries);
  const count = flights ? samples.data?.total ?? 0 : item.routes.length;
  const loading = flights && samples.isFetching;
  return <section data-shortcut-context="stems" className="absolute inset-0 flex min-h-0 flex-col bg-background">
    <DetailViewHeader parent={detail.routeId ? '关联完整路径' : '主路径'}
      title={flights ? '参考航班' : '关联完整路径'} onBack={back}>
      <span className="font-mono">{detail.routeId ?? item.stem_id}</span>
      <span>{MOVEMENT_LABELS[item.movement]}</span><span>{item.runway_ref}</span>
    </DetailViewHeader>
    <DataTableContainer loading={loading}>
      {flights ? <Table actionSlots={2}>
        <TableHeader><TableRow>
          <TableHead kind="identifier">航班</TableHead><TableHead kind="identifier">机位</TableHead>
          <TableHead kind="time">开始时间</TableHead><TableHead kind="numeric">观测点</TableHead>
          <TableActionHead>操作</TableActionHead>
        </TableRow></TableHeader>
        <TableBody>{!samples.isError && samples.data?.items.map(row => {
          const key = row.flight_key;
          const onMap = pinned.has(key);
          return <TableRow key={key}>
            <TableCell kind="identifier" title={row.flight_id}>{formatFlightLabel(row)}</TableCell>
            <TableCell kind="identifier">{row.stand_position ?? '—'}</TableCell>
            <FlightStartTimeCell item={row} />
            <SubviewCountCell count={row.point_count} label="查看观测记录" onOpen={() => onOpenDetail(key)} />
            <TableActionCell><TableActions>
              <SurfaceDetailsButton flightKey={key} movement={row.movement_type} status={row.match.status} label={formatFlightLabel(row)} />
              <IconActionButton inline label={onMap ? '移出地图' : '加入地图'} active={onMap}
                onClick={() => onMap ? mapActions.setFlight({ key, value: null }) : void pinFlight(key, formatFlightLabel(row))}>
                {onMap ? <PushPinSlash /> : <PushPin />}
              </IconActionButton>
            </TableActions></TableActionCell>
          </TableRow>;
        })}</TableBody>
      </Table> : <Table actionSlots={1}>
        <TableHeader><TableRow>
          <TableHead kind="identifier">完整路径</TableHead><TableHead kind="identifier">机位</TableHead>
          <TableHead kind="identifier">连接段</TableHead><TableHead kind="numeric">长度 (m)</TableHead>
          <TableHead kind="numeric">参考架次</TableHead><TableActionHead>操作</TableActionHead>
        </TableRow></TableHeader>
        <TableBody>{item.routes.slice((page - 1) * size, page * size).map(route =>
          <TableRow key={route.route_id}>
            <TableCell kind="identifier">{route.route_id}</TableCell>
            <TableCell kind="identifier">{route.stand_ref}</TableCell>
            <TableCell kind="identifier">{route.link_id ?? '—'}</TableCell>
            <TableCell kind="numeric">{Math.round(route.total_length_m)}</TableCell>
            <SubviewCountCell count={route.reference_count} label="参考航班" onOpen={() =>
              showStemDetail({ id: item.stem_id, view: 'flights', routeId: route.route_id })} />
            <TableActionCell><TableActions>
              <IconActionButton inline label="定位完整路径" onClick={() => stems.inspect(item, route.link_id)}><Crosshair /></IconActionButton>
            </TableActions></TableActionCell>
          </TableRow>)}</TableBody>
      </Table>}
      {!loading && flights && (!count || samples.isError) && <Empty><EmptyDescription>
        {samples.isError ? '参考航班加载失败' : '暂无参考航班'}
      </EmptyDescription></Empty>}
    </DataTableContainer>
    <PaginationFooter>
      <TablePagination page={count ? page : 0} totalPages={Math.ceil(count / size)} totalItems={count}
        pageSize={size} disabled={loading} itemLabel={flights ? '架次' : '条路径'}
        onPageChange={flights ? samples.changePage : setPage}
        onPageSizeChange={value => { setSize(value); setPage(1); }} />
    </PaginationFooter>
  </section>;
}
