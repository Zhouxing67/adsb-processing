import { InspectionSourceSwitch, MapRailFooter } from '@/components/ui/inspection-stepper';
import { Checkbox } from '@/components/ui/checkbox';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { workbenchQueryKeys } from '@/api/workbenchQueries';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { FilterBar } from '@/components/ui/workbench-shell';
import { FilterRow, BulkActionBar, SegmentedFilter } from '@/components/ui/control-layout';
import { Select, SelectTrigger, SelectValue, SelectContent, SelectItem } from '@/components/ui/select';
import { MultiSelectFilter } from '@/components/ui/multi-select-filter';
import { Popover, PopoverTrigger, PopoverContent } from '@/components/ui/popover';
import { TooltipProvider } from '@/components/ui/tooltip';
import { Toggle } from '@/components/ui/toggle';
import { MapToolbar } from '@/features/layout/MapToolbar';
import '@/styles/index.css';

const client = new QueryClient();
client.setQueryData(workbenchQueryKeys.state(), { flight_mode: true, capabilities: { can_edit_graph: false } });
function Harness() {
  const [source, setSource] = useState('table');
  const [railAction, setRailAction] = useState('');
  const [choice, setChoice] = useState('a');
  const [query, setQuery] = useState('');
  const [direction, setDirection] = useState('A');
  const [selected, setSelected] = useState<string[]>([]);
  const [locked, setLocked] = useState(false);
  const [spread, setSpread] = useState(true);
  const [format, setFormat] = useState('');
  return <>
    <div className="w-[360px]" data-testid="filters"><FilterBar>
      <FilterRow>
        <Input aria-label="Query" className="w-[120px]" value={query} onChange={event => setQuery(event.target.value)} />
        <Select value={direction} onValueChange={setDirection}><SelectTrigger aria-label="Direction" className="w-[120px]"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="A">A</SelectItem><SelectItem value="B">B</SelectItem></SelectContent></Select>
        <MultiSelectFilter options={[{ value: 'one', label: 'One' }, { value: 'two', label: 'Two' }]} value={selected} onChange={setSelected} placeholder="Options" searchPlaceholder="Search options" ariaLabel="Options" className="w-[120px]" />
        <Button>Apply</Button>
      </FilterRow>
      <SegmentedFilter><Toggle size="sm" pressed>All</Toggle><Toggle size="sm">Pending</Toggle></SegmentedFilter>
    </FilterBar></div>
    <BulkActionBar active={selected.length > 0}><Button size="sm">Bulk</Button></BulkActionBar>
    <Card data-testid="static">Static</Card>
    <Popover><PopoverTrigger asChild><Button>Open form</Button></PopoverTrigger>
      <PopoverContent aria-label="Form"><Input aria-label="Form field" /></PopoverContent></Popover>
    <div className="relative h-32" data-testid="map-container"><MapToolbar zoomLocked={locked} onToggleZoomLocked={() => setLocked(value => !value)} spreadRoutes={spread} onToggleSpreadRoutes={() => setSpread(value => !value)} onExportImage={(type, options) => setFormat([type, options.longSide].filter(Boolean).join(' '))} /></div>
    <InspectionSourceSwitch source={source} label="Inspection source" onTable={() => setSource('table')} onManual={() => setSource('manual')} />
    <MapRailFooter disabled={false} fitLabel="Fit rail" clearLabel="Clear rail" onFitAll={() => setRailAction('fit')} onClear={() => setRailAction('clear')} />
    <output data-testid="rail-action">{railAction}</output>
    <Checkbox aria-label="P1 checkbox" />
    <Checkbox aria-label="P1 disabled checkbox" disabled />
    <RadioGroup value={choice} onValueChange={setChoice}>
      <RadioGroupItem value="a" aria-label="P1 radio A" />
      <RadioGroupItem value="b" aria-label="P1 radio B" />
      <RadioGroupItem value="c" aria-label="P1 disabled radio" disabled />
    </RadioGroup>
    <output data-testid="format">{format}</output>
    <output data-testid="values">{JSON.stringify({ query, direction, selected })}</output>
  </>;
}
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={client}><TooltipProvider delayDuration={0}><Harness /></TooltipProvider></QueryClientProvider>);
