# Run on a project copy in a fresh Windows PowerShell 5.1 x64 process.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $ProjectCopy,
    [Parameter(Mandatory)][string] $OutputDirectory,
    [string] $EngineeringDll
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($PSVersionTable.PSEdition -ne 'Desktop' -or -not [Environment]::Is64BitProcess) {
    throw 'Use Windows PowerShell 5.1 x64 (.NET Framework) with the installed Openness API.'
}
$entry = Get-Item -LiteralPath $ProjectCopy
if ($entry.Extension -notmatch '^\.ap(17|18|19|20)$') {
    throw 'Select an unarchived .ap17, .ap18, .ap19 or .ap20 project copy.'
}
$major = $Matches[1]
if (-not $EngineeringDll) {
    $EngineeringDll = Join-Path $env:ProgramFiles "Siemens\Automation\Portal V$major\PublicAPI\V$major\Siemens.Engineering.dll"
}
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
if ((Test-Path -LiteralPath $target) -or
    $target.StartsWith($entry.DirectoryName.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Specify a new output folder outside the project directory.'
}
$api = (Get-Item -LiteralPath $EngineeringDll).FullName
$identity = [Reflection.AssemblyName]::GetAssemblyName($api)
if ($identity.Name -ne 'Siemens.Engineering' -or $identity.Version.Major -ne [int]$major) {
    throw "Openness V$major is required for this project."
}

# Compile against the local PublicAPI only. No Siemens assemblies go into the distribution.
[void][Reflection.Assembly]::LoadFrom($api)
Add-Type -ReferencedAssemblies @($api, 'System.Xml.dll', 'System.Core.dll') -TypeDefinition @'
using System;
using System.IO;
using System.Xml;
using Siemens.Engineering;
using Siemens.Engineering.HW;
using Siemens.Engineering.HW.Features;
using Siemens.Engineering.SW;
using Siemens.Engineering.SW.Blocks;

public sealed class OpennessCapture
{
    private readonly XmlDocument report = new XmlDocument();
    private readonly string output;
    private int count;

    public OpennessCapture(string directory) { output = directory; }

    public void Read(string path)
    {
        using (var tia = new TiaPortal(TiaPortalMode.WithoutUserInterface))
        {
            Project project = tia.Projects.Open(new FileInfo(path), null, ProjectOpenMode.Secondary);
            try
            {
                if (project.IsPrimary)
                    throw new InvalidOperationException("Expected a read-only secondary project.");
                XmlElement root = report.CreateElement("Project");
                report.AppendChild(root);
                root.SetAttribute("mode", "Secondary");
                root.SetAttribute("name", project.Name);
                root.SetAttribute("path", project.Path.FullName);
                root.SetAttribute("version", project.Version);
                root.SetAttribute("api", typeof(TiaPortal).Assembly.GetName().Version.ToString());
                foreach (Device device in project.Devices) VisitDevice(device);
                foreach (DeviceUserGroup group in project.DeviceGroups) VisitGroup(group);
                foreach (Device device in project.UngroupedDevicesGroup.Devices) VisitDevice(device);
            }
            finally { project.Close(); }
        }
        // A failed or interrupted walk must not leave a complete-looking manifest.
        report.Save(Path.Combine(output, "openness.xml"));
    }

    private void VisitGroup(DeviceUserGroup group)
    {
        foreach (Device device in group.Devices) VisitDevice(device);
        foreach (DeviceUserGroup child in group.Groups) VisitGroup(child);
    }

    private void VisitDevice(Device device)
    {
        foreach (DeviceItem item in device.DeviceItems) VisitItem(item);
    }

    private void VisitItem(DeviceItem item)
    {
        SoftwareContainer container = ((IEngineeringServiceProvider)item).GetService<SoftwareContainer>();
        PlcSoftware software = container == null ? null : container.Software as PlcSoftware;
        if (software != null)
        {
            XmlElement cpu = report.CreateElement("PLC");
            cpu.SetAttribute("name", software.Name);
            report.DocumentElement.AppendChild(cpu);
            foreach (PlcBlock block in software.BlockGroup.Blocks) Export(cpu, block);
            foreach (PlcBlockUserGroup group in software.BlockGroup.Groups) ExportGroup(cpu, group);
        }
        foreach (DeviceItem child in item.DeviceItems) VisitItem(child);
    }

    private void ExportGroup(XmlElement cpu, PlcBlockUserGroup group)
    {
        foreach (PlcBlock block in group.Blocks) Export(cpu, block);
        foreach (PlcBlockUserGroup child in group.Groups) ExportGroup(cpu, child);
    }

    private void Export(XmlElement cpu, PlcBlock block)
    {
        if (!(block is DataBlock)) return;
        XmlElement db = report.CreateElement("DB");
        cpu.AppendChild(db);
        db.SetAttribute("name", block.Name);
        db.SetAttribute("number", block.Number.ToString());
        string filename = (++count).ToString("D6") + ".xml";
        try
        {
            block.Export(new FileInfo(Path.Combine(output, filename)),
                         ExportOptions.WithDefaults | ExportOptions.WithReadOnly);
            db.SetAttribute("file", filename);
        }
        catch (EngineeringException ex) { db.SetAttribute("error", ex.Message); }
    }
}
'@
[void](New-Item -ItemType Directory -Path $target)
[OpennessCapture]::new($target).Read($entry.FullName)
Write-Output (Join-Path $target 'openness.xml')
