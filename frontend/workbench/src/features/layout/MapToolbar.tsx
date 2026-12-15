import { surfaceBrowseActions, useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { FloatingToolbar, ToolbarSeparator } from '@/components/ui/control-layout';
import { Label } from '@/components/ui/label';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { IconActionButton } from '@/components/ui/workbench-shell';
import type { MapExportFormat } from '@/features/map/mapExport';
import { DownloadSimple as Download, FileCode as FileCode2, GitFork, Image, LockSimple as Lock, Graph as Network, PencilSimple as Pencil, MagnifyingGlass as Search, LockSimpleOpen as Unlock } from '@phosphor-icons/react';
import { useState } from 'react';

interface MapToolbarProps {
  editing?: boolean;
  onEditing?(): void;
  zoomLocked?: boolean;
  onToggleZoomLocked?(): void;
  spreadRoutes?: boolean;
  onToggleSpreadRoutes?(): void;
  exporting?: boolean;
  onExportImage?(format: MapExportFormat, options?: { includeAnnotations: boolean }): void;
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

  const handleExport = (format: MapExportFormat) => {
    setExportOpen(false);
    onExportImage?.(format, { includeAnnotations });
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
            label="共边分束与聚合"
            tooltip={spreadRoutes ? '关闭共边分束与聚合' : '开启共边分束与聚合'}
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
            <PopoverContent align="start" padding="menu" className="w-44">
              <div className="workbench-menu-list">
                <Button
                  variant="ghost"
                  className="workbench-menu-item justify-start text-xs"
                  disabled={exporting}
                  onClick={() => handleExport('png')}
                >
                  <Image className="h-3.5 w-3.5 shrink-0 text-primary" />
                  <span>导出 PNG</span>
                </Button>
                <Button
                  variant="ghost"
                  className="workbench-menu-item justify-start text-xs"
                  disabled={exporting}
                  onClick={() => handleExport('svg')}
                >
                  <FileCode2 className="h-3.5 w-3.5 shrink-0 text-accent-teal" />
                  <span>导出 SVG</span>
                </Button>
                <div className="my-1 border-t border-border" />
                <Label className="flex cursor-pointer items-center gap-2 px-2 py-1 text-xs font-normal text-muted-foreground hover:text-foreground">
                  <Checkbox
                    checked={includeAnnotations}
                    onCheckedChange={checked => setIncludeAnnotations(checked === true)}
                  />
                  <span>{onToggleSpreadRoutes ? '附带比例尺与走廊图例' : '附带比例尺'}</span>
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
