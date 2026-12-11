import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { Button } from '@/components/ui/button';
import { FloatingToolbar, ToolbarSeparator } from '@/components/ui/control-layout';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { IconActionButton } from '@/components/ui/workbench-shell';
import type { MapExportFormat } from '@/features/map/mapExport';
import { editorActions, useEditorStore } from '@/state/editor/useEditorStore';
import { DownloadSimple as Download, FileCode as FileCode2, GitFork, Image, LockSimple as Lock, Graph as Network, PencilSimple as Pencil, MagnifyingGlass as Search, LockSimpleOpen as Unlock } from '@phosphor-icons/react';
import { useState } from 'react';

interface MapToolbarProps {
  editing: boolean;
  onEditing(): void;
  zoomLocked?: boolean;
  onToggleZoomLocked?(): void;
  spreadRoutes?: boolean;
  onToggleSpreadRoutes?(): void;
  exporting?: boolean;
  onExportImage?(format: MapExportFormat): void;
}

export function MapToolbar({
  editing,
  onEditing,
  zoomLocked = false,
  onToggleZoomLocked,
  spreadRoutes = true,
  onToggleSpreadRoutes,
  exporting = false,
  onExportImage,
}: MapToolbarProps) {
  const searchOpen = useEditorStore(store => store.searchOpen);
  const topologyOpen = useEditorStore(store => store.topologyOpen);
  const workbenchState = useWorkbenchState();
  const [exportOpen, setExportOpen] = useState(false);

  const handleExport = (format: MapExportFormat) => {
    setExportOpen(false);
    onExportImage?.(format);
  };
  return (
    <FloatingToolbar className="map-tools z-[800]">
      <IconActionButton
        active={searchOpen}
        size="icon"
        label="搜索"
        tooltip="搜索图要素"
        onClick={() => editorActions.setPanel({ panel: 'searchOpen', value: !searchOpen })}
      >
        <Search className="h-4 w-4" />
      </IconActionButton>
      <IconActionButton
        active={topologyOpen}
        size="icon"
        label="拓扑检查"
        tooltip="拓扑检查"
        onClick={() => editorActions.setPanel({ panel: 'topologyOpen', value: !topologyOpen })}
      >
        <Network className="h-4 w-4" />
      </IconActionButton>
      {onToggleZoomLocked && (
        <IconActionButton
          active={zoomLocked}
          size="icon"
          aria-pressed={zoomLocked}
          label={zoomLocked ? '解除缩放锁' : '锁定缩放'}
          tooltip={zoomLocked ? '解除缩放锁' : '锁定缩放'}
          onClick={onToggleZoomLocked}
        >
          {zoomLocked ? <Lock className="h-4 w-4" /> : <Unlock className="h-4 w-4" />}
        </IconActionButton>
      )}
      {workbenchState?.flight_mode && onToggleSpreadRoutes && (
        <>
          <ToolbarSeparator />
          <IconActionButton
            active={spreadRoutes}
            size="icon"
            aria-pressed={spreadRoutes}
            label="路径分束"
            tooltip={spreadRoutes ? '关闭路径分束' : '路径分束'}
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
            <PopoverContent align="start" padding="menu" className="w-36">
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
              </div>
            </PopoverContent>
          </Popover>
        </>
      )}
      {workbenchState?.capabilities.can_edit_graph && (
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
