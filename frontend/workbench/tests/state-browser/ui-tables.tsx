import { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Crosshair } from '@phosphor-icons/react';
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell, TableActionHead, TableActionCell, TableActions, TableCellStack, TableSecondary } from '@/components/ui/table';
import { Button } from '@/components/ui/button';
import { DataTableContainer, IconActionButton, InlineEditTrigger, SortableTableHead } from '@/components/ui/workbench-shell';
import { TooltipProvider } from '@/components/ui/tooltip';
import '@/styles/index.css';

function Sample({ label, slots }: { label: string; slots: number }) {
  const [sorted, setSorted] = useState(false);
  return <DataTableContainer data-testid={label} className="h-52 flex-none">
    <Table actionSlots={slots}>
      <TableHeader><TableRow>
        <TableHead kind="sequence" sticky="start">序号</TableHead>
        <TableHead kind="identifier">标识</TableHead>
        <SortableTableHead kind="numeric" label="数量" active={sorted} direction="asc" onToggle={() => setSorted(value => !value)} />
        <TableHead kind="time">时间</TableHead>
        <TableHead kind="note">备注</TableHead>
        <TableActionHead>操作</TableActionHead>
      </TableRow></TableHeader>
      <TableBody>{Array.from({ length: 10 }, (_, index) => <TableRow key={index} className="group workbench-state-item" data-current={index === 0}>
        <TableCell kind="sequence" sticky="start" className="workbench-state-leading">{index + 1}</TableCell>
        <TableCell kind="identifier"><TableCellStack>
          <InlineEditTrigger>CA1652</InlineEditTrigger>
          {index === 1 && <TableSecondary>候选 <span className="table-secondary-value">337</span></TableSecondary>}
        </TableCellStack></TableCell>
        <TableCell kind="numeric"><Button variant="ghost" className="table-cell-link">57</Button></TableCell>
        <TableCell kind="time">2024-09-28 12:32:00 UTC</TableCell>
        <TableCell kind="note"><InlineEditTrigger><span className="truncate">{'长备注内容'.repeat(30)}</span></InlineEditTrigger></TableCell>
        <TableActionCell><TableActions>{Array.from({ length: slots }, (_, slot) => <IconActionButton inline key={slot} label={`操作 ${slot}`}><Crosshair /></IconActionButton>)}</TableActions></TableActionCell>
      </TableRow>)}</TableBody>
    </Table>
  </DataTableContainer>;
}
createRoot(document.getElementById('root')!).render(<TooltipProvider>
  <Sample label="flights" slots={6} /><Sample label="routes" slots={4} /><Sample label="observations" slots={1} />
</TooltipProvider>);
