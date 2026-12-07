import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Separator } from '@/components/ui/separator';
import { Spinner } from '@/components/ui/spinner';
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
    <Card className="map-tools absolute left-3.5 top-3.5 z-[800] flex items-center gap-1 bg-background/95 p-1 shadow-sm backdrop-blur-xs">
      <IconActionButton
        variant={searchOpen ? 'secondary' : 'ghost'}
        size="icon"
        label="搜索"
        tooltip="搜索图要素"
        onClick={() => editorActions.setPanel({ panel: 'searchOpen', value: !searchOpen })}
      >
        <Search className="h-4 w-4" />
      </IconActionButton>
      <IconActionButton
        variant={topologyOpen ? 'secondary' : 'ghost'}
        size="icon"
        label="拓扑检查"
        tooltip="拓扑检查"
        onClick={() => editorActions.setPanel({ panel: 'topologyOpen', value: !topologyOpen })}
      >
        <Network className="h-4 w-4" />
      </IconActionButton>
      {onToggleZoomLocked && (
        <IconActionButton
          variant={zoomLocked ? 'secondary' : 'ghost'}
          size="icon"
          className={zoomLocked ? 'text-primary' : 'text-muted-foreground hover:text-foreground'}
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
          <Separator orientation="vertical" className="mx-0.5 h-5" />
          <IconActionButton
            variant={spreadRoutes ? 'secondary' : 'ghost'}
            size="icon"
            className={spreadRoutes ? 'text-accent-teal' : 'text-muted-foreground hover:text-foreground'}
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
          <Separator orientation="vertical" className="mx-0.5 h-5" />
          <Popover open={exportOpen} onOpenChange={setExportOpen}>
            <PopoverTrigger asChild>
              <IconActionButton
                variant={exportOpen ? 'secondary' : 'ghost'}
                size="icon"
                disabled={exporting}
                label="导出图片"
                tooltip="导出图片"
              >
                {exporting ? <Spinner className="h-4 w-4" /> : <Download className="h-4 w-4" />}
              </IconActionButton>
            </PopoverTrigger>
            <PopoverContent align="start" className="w-36 p-1">
              <div className="grid gap-0.5">
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-8 justify-start gap-2 px-2 text-xs"
                  disabled={exporting}
                  onClick={() => handleExport('png')}
                >
                  <Image className="h-3.5 w-3.5 shrink-0 text-primary" />
                  <span>导出 PNG</span>
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-8 justify-start gap-2 px-2 text-xs"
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
          size="sm"
          className="h-8 px-2.5"
          aria-pressed={editing}
          onClick={onEditing}
        >
          <Pencil className="h-3.5 w-3.5" />
          {editing ? '退出编辑' : '编辑图'}
        </Button>
      )}
    </Card>
  );
}
