import { surfaceBrowseActions, useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { FloatingToolbar, ToolbarSeparator } from '@/components/ui/control-layout';
import { Label } from '@/components/ui/label';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { Input } from '@/components/ui/input';
import { DEFAULT_LONG_SIDE, sizeError, type MapExportFormat, type MapExportOptions } from '@/features/map/exportSize';
import { DownloadSimple as Download, FileCode as FileCode2, GitFork, Image, LockSimple as Lock, Graph as Network, PencilSimple as Pencil, MagnifyingGlass as Search, LockSimpleOpen as Unlock } from '@phosphor-icons/react';
import { useId, useState } from 'react';

interface MapToolbarProps {
  editing?: boolean;
  onEditing?(): void;
  zoomLocked?: boolean;
  onToggleZoomLocked?(): void;
  spreadRoutes?: boolean;
  onToggleSpreadRoutes?(): void;
  exporting?: boolean;
  onExportImage?(format: MapExportFormat, options: MapExportOptions): void;
}

export function MapToolbar({
  editing = false,
  onEditing,
  zoomLocked = false,
  onToggleZoomLocked,
  spreadRoutes = true,
  onToggleSpreadRoutes,
  exporting = false,
  onExportImage,
}: MapToolbarProps) {
  const searchOpen = useSurfaceBrowseStore(store => store.searchOpen);
  const topologyOpen = useSurfaceBrowseStore(store => store.topologyOpen);
  const [exportOpen, setExportOpen] = useState(false);
  const [includeAnnotations, setIncludeAnnotations] = useState(true);

  const sizeId = useId();
  const [size, setSize] = useState('');
  const longSide = size === '' ? undefined : /^\d+$/.test(size) ? Number(size) : NaN;
  const invalid = longSide === undefined ? '' : sizeError(longSide, 'svg');
  const pngError = longSide === undefined ? '' : sizeError(longSide, 'png');

  const handleExport = (format: MapExportFormat) => {
    setExportOpen(false);
    onExportImage?.(format, { includeAnnotations, longSide });
  };
  return (
    <FloatingToolbar className="map-tools z-[800]">
      <IconActionButton
        active={searchOpen}
        size="icon"
        label="搜索"
        tooltip="搜索图要素"
        onClick={() => surfaceBrowseActions.setPanel({ panel: 'searchOpen', value: !searchOpen })}
      >
        <Search className="h-4 w-4" />
      </IconActionButton>
      <IconActionButton
        active={topologyOpen}
        size="icon"
        label="拓扑检查"
        tooltip="拓扑检查"
        onClick={() => surfaceBrowseActions.setPanel({ panel: 'topologyOpen', value: !topologyOpen })}
      >
        <Network className="h-4 w-4" />
      </IconActionButton>
      {onToggleZoomLocked && (
        <IconActionButton
          active={zoomLocked}
          size="icon"
          aria-pressed={zoomLocked}
          label={zoomLocked ? '解除定位缩放锁' : '锁定定位缩放'}
          tooltip={zoomLocked ? '解除定位缩放锁' : '锁定定位缩放'}
          onClick={onToggleZoomLocked}
        >
          {zoomLocked ? <Lock className="h-4 w-4" /> : <Unlock className="h-4 w-4" />}
        </IconActionButton>
      )}
      {onToggleSpreadRoutes && (
        <>
          <ToolbarSeparator />
          <IconActionButton
            active={spreadRoutes}
            size="icon"
            aria-pressed={spreadRoutes}
            label="共边分束"
            tooltip={spreadRoutes ? '关闭共边分束' : '开启共边分束'}
            onClick={onToggleSpreadRoutes}
          >
            <GitFork className="h-4 w-4" />
          </IconActionButton>
        </>
      )}
      {onExportImage && (
        <>
          <ToolbarSeparator />
          <Popover open={exportOpen} onOpenChange={setExportOpen}>
            <PopoverTrigger asChild>
              <IconActionButton
                active={exportOpen}
                size="icon"
                disabled={exporting}
                busy={exporting}
                label="导出图片"
                tooltip="导出图片"
              >
                <Download className="h-4 w-4" />
              </IconActionButton>
            </PopoverTrigger>
            <PopoverContent align="start" padding="menu" className="w-64">
              <div className="grid gap-2 p-2">
                <div className="flex items-center justify-between">
                  <Label htmlFor={sizeId}>导出长边（px）</Label>
                  <Button variant="ghost" size="xs" disabled={!size} onClick={() => setSize('')}>恢复默认</Button>
                </div>
                <Input id={sizeId} inputMode="numeric" placeholder="按格式使用默认值"
                  value={size} onChange={event => setSize(event.target.value.trim())}
                  aria-invalid={Boolean(invalid)} aria-describedby={sizeId + '-hint'} />
                <div className="grid grid-cols-4 gap-1">
                  {[800, 1200, 1800, 2400].map(px => (
                    <Button key={px} size="sm" active={size === String(px)} aria-pressed={size === String(px)}
                      onClick={() => setSize(String(px))}>{px}</Button>
                  ))}
                </div>
                <span id={sizeId + '-hint'} className="text-xs text-muted-foreground" aria-live="polite">
                  {pngError || '短边按比例自动计算'}
                </span>
              </div>
              <div className="my-1 border-t border-border" />
              <div className="workbench-menu-list">
                <Button
                  variant="ghost"
                  className="workbench-menu-item justify-start text-xs"
                  aria-label="导出 PNG"
                  disabled={exporting || Boolean(pngError)}
                  onClick={() => handleExport('png')}
                >
                  <Image className="h-3.5 w-3.5 shrink-0 text-primary" />
                  <span>导出 PNG</span>
                  <span aria-hidden="true" className="ml-auto tabular-nums">{invalid ? '—' : (longSide ?? DEFAULT_LONG_SIDE.png) + ' px'}</span>
                </Button>
                <Button
                  variant="ghost"
                  className="workbench-menu-item justify-start text-xs"
                  aria-label="导出 SVG"
                  disabled={exporting || Boolean(invalid)}
                  onClick={() => handleExport('svg')}
                >
                  <FileCode2 className="h-3.5 w-3.5 shrink-0 text-accent-teal" />
                  <span>导出 SVG</span>
                  <span aria-hidden="true" className="ml-auto tabular-nums">{invalid ? '—' : (longSide ?? DEFAULT_LONG_SIDE.svg) + ' px'}</span>
                </Button>
                <div className="my-1 border-t border-border" />
                <Label className="flex cursor-pointer items-center gap-2 px-2 py-1 text-xs font-normal text-muted-foreground hover:text-foreground">
                  <Checkbox
                    checked={includeAnnotations}
                    onCheckedChange={checked => setIncludeAnnotations(checked === true)}
                  />
                  <span>附带比例尺</span>
                </Label>
              </div>
            </PopoverContent>
          </Popover>
        </>
      )}
      {onEditing && (
        <Button
          variant={editing ? 'default' : 'ghost'}
          size="default"
          aria-pressed={editing}
          onClick={onEditing}
        >
          <Pencil className="h-3.5 w-3.5" />
          {editing ? '退出编辑' : '编辑图'}
        </Button>
      )}
    </FloatingToolbar>
  );
}
