// One deployment per lease. Names must match lifecycle.order for partial teardown.
param prefix string
param storageName string
param containerName string
param mode 'verify' | 'rollout' | 'load' | 'candidate' | 'qualification' | 'benchmark' | 'recovery'
param generation 'v5' | 'v7' = 'v5'
param publicKey string
param adminUser string = 'wirelab'
@minLength(4)
@maxLength(4)
param shutdownUtc string
param location string = resourceGroup().location

var roles = mode == 'load' ? ['origin', 'driver'] : ['origin']
var size = mode == 'verify' ? 'Standard_D8s_${generation}' : 'Standard_D4s_${generation}'

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageName
  location: location
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }
  resource blobs 'blobServices' = {
    name: 'default'
    resource inputs 'containers' = {
      name: containerName
      properties: { publicAccess: 'None' }
    }
  }
}

// The only public address belongs to the outbound gateway.
resource ip 'Microsoft.Network/publicIPAddresses@2024-05-01' = {
  name: '${prefix}-ip'
  location: location
  sku: { name: 'Standard' }
  properties: { publicIPAllocationMethod: 'Static' }
}

resource nat 'Microsoft.Network/natGateways@2024-05-01' = {
  name: '${prefix}-nat'
  location: location
  sku: { name: 'Standard' }
  properties: {
    publicIpAddresses: [{ id: ip.id }]
  }
}

resource network 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: '${prefix}-net'
  location: location
  properties: {
    addressSpace: { addressPrefixes: ['10.73.0.0/24'] }
    subnets: [
      {
        name: 'private'
        properties: {
          addressPrefix: '10.73.0.0/24'
          natGateway: { id: nat.id }
          defaultOutboundAccess: false
        }
      }
    ]
  }
}

resource nics 'Microsoft.Network/networkInterfaces@2024-05-01' = [for (role, i) in roles: {
  name: '${prefix}-${role}-nic'
  location: location
  properties: {
    ipConfigurations: [
      {
        name: 'private'
        properties: {
          privateIPAllocationMethod: 'Static'
          privateIPAddress: '10.73.0.${4 + i}'
          subnet: { id: network.properties.subnets[0].id }
        }
      }
    ]
  }
}]

resource machines 'Microsoft.Compute/virtualMachines@2024-11-01' = [for (role, i) in roles: {
  name: '${prefix}-${role}'
  location: location
  properties: {
    hardwareProfile: { vmSize: size }
    storageProfile: {
      imageReference: {
        publisher: 'Canonical'
        offer: 'ubuntu-24_04-lts'
        sku: 'server'
        version: 'latest'
      }
      osDisk: {
        name: '${prefix}-${role}-os'
        createOption: 'FromImage'
        deleteOption: 'Delete'
        diskSizeGB: 128
        managedDisk: { storageAccountType: 'StandardSSD_LRS' }
      }
    }
    osProfile: {
      computerName: '${prefix}-${role}'
      adminUsername: adminUser
      linuxConfiguration: {
        disablePasswordAuthentication: true
        ssh: {
          publicKeys: [
            {
              path: '/home/${adminUser}/.ssh/authorized_keys'
              keyData: publicKey
            }
          ]
        }
      }
    }
    networkProfile: {
      networkInterfaces: [{ id: nics[i].id }]
    }
  }
}]

resource shutdown 'Microsoft.DevTestLab/schedules@2018-09-15' = [for (role, i) in roles: {
  name: 'shutdown-computevm-${prefix}-${role}'
  location: location
  properties: {
    status: 'Enabled'
    taskType: 'ComputeVmShutdownTask'
    targetResourceId: machines[i].id
    dailyRecurrence: { time: shutdownUtc }
    timeZoneId: 'UTC'
    notificationSettings: { status: 'Disabled' }
  }
}]
